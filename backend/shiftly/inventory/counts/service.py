"""Store-scoped physical count lifecycle, including explicit first shelf assignment."""
import hashlib
import json
import re
from decimal import Decimal
from uuid import uuid4

import psycopg
from backend.shiftly.identity.contracts import IdentityError
from ..repository import InventoryRepository
from ..movements import MovementRepository
from ..packages import PackageRepository
from .. import validation as valid
from . import validation as measured
from .repository import CountRepository, MAX_LINES, observation


def conflict(message, reason='state_conflict'):
    raise IdentityError('conflict',message,reason=reason)


def found(value):
    if value is None:
        raise IdentityError('not_found','This inventory record is unavailable in your store.')
    return value


def shelf_filter(value):
    if value in ('','unassigned'):
        return value
    return valid.identifier(value)


class CountService:
    def __init__(self, connect, accounts):
        self.connect, self.accounts = connect, accounts
        self.repository = CountRepository()
        self.audit = InventoryRepository()

    def actor(self, connection, token, capability='inventory.view', expected=None, *, writing=False):
        actor = (self.accounts.require_selected_store(token,capability,connection=connection,expected_store_id=expected)
                 if writing else self.accounts.require(token,capability,connection=connection))
        if actor.business_id is None or 'inventory.view' not in actor.capabilities:
            raise IdentityError('forbidden','Inventory access is required for this store.',reason='permission_denied')
        return actor

    def write(self, token, fields, capability, operation, payload, change, *, owner_only=False, authorize=None):
        request_id = valid.identifier(fields.get('requestId'))
        fingerprint = hashlib.sha256(json.dumps([operation,payload],sort_keys=True,separators=(',',':')).encode()).hexdigest()
        try:
            with self.connect() as connection:
                actor = self.actor(connection,token,capability,fields.get('expectedStoreId'),writing=True)
                if owner_only and actor.role != 'owner':
                    raise IdentityError('forbidden','Only the business owner can reset stock.',reason='permission_denied')
                if authorize is not None:
                    authorize(actor)
                MovementRepository.lock_store(connection,actor)
                replay = self.audit.replay(connection,actor,request_id)
                if replay:
                    if replay[0] != fingerprint:
                        conflict('This request already describes another change. Reload before changing it.')
                    return replay[1]
                target, before, result = change(connection,actor)
                self.audit.record(connection,actor,request_id,fingerprint,operation,target,before,result,result)
                return result
        except psycopg.errors.UniqueViolation as error:
            raise IdentityError('conflict','A count is already open for this store. Reload to resume it.',reason='state_conflict') from error

    def dashboard(self, token):
        with self.connect() as connection:
            actor = self.actor(connection,token)
            return self.repository.dashboard(connection,actor)

    def start(self, token, fields):
        workflow = fields.get('workflow','single')
        if workflow not in ('single','back_front'):
            valid.invalid('Choose a supported count workflow.')
        day = measured.business_date(fields.get('businessDate'))
        def change(connection, actor):
            if self.repository.dashboard(connection,actor)['openCount']:
                conflict('A count is already open for this store. Resume it before starting another.')
            scope = self.repository.scope(connection,actor)
            if not scope:
                conflict('Add at least one active product to the business catalog before starting a count.')
            required_lines = len(scope) + (len({row['product_id'] for row in scope}) if workflow=='back_front' else 0)
            if required_lines>MAX_LINES:
                conflict('This store has too many count locations for a single count. Contact your administrator.')
            if any(row['base_unit'] not in ('each','g','kg') for row in scope):
                conflict('A legacy volume product needs a supported stock unit before counting. Ask the catalog administrator.')
            count_id = str(uuid4())
            self.repository.create(connection,actor,count_id,day,scope,workflow)
            return count_id,None,self.repository.summary(connection,actor,count_id)
        return self.write(token,fields,'counts.submit','count.started',day if workflow=='back_front' else [day,workflow],change)

    def reconciliation(self, connection, actor, count, *, lock=False):
        locked_product_ids = self.repository.lock_configuration(connection,actor) if lock else None
        snapshot = self.repository.snapshot_scope(connection,actor,count['id'])
        existing_ids = {row['product_id'] for row in snapshot}
        full_scope = self.repository.scope(connection,actor,locked_product_ids) if locked_product_ids is not None else self.repository.scope(connection,actor)
        existing_scope = [row for row in full_scope if row['product_id'] in existing_ids]
        existing_scope_ids = {row['product_id'] for row in existing_scope}
        if existing_scope_ids != existing_ids:
            return None
        snapshot_products = {}
        snapshot_shelves = {}
        for row in snapshot:
            snapshot_products[row['product_id']] = row
            snapshot_shelves.setdefault(row['product_id'],[]).append((row['shelf_id'],row['shelf_name']))
        current_products = {}
        current_shelves = {}
        for row in existing_scope:
            current_products[row['product_id']] = row
            current_shelves.setdefault(row['product_id'],[]).append((row['shelf_id'],row['shelf_name'] or 'Unassigned'))
        if any(snapshot_products[product_id]['base_unit'] != current_products[product_id]['base_unit']
               or snapshot_shelves[product_id] != current_shelves[product_id] for product_id in existing_ids):
            return None
        missing = [row for row in full_scope if row['product_id'] not in existing_ids]
        added_lines = len(missing) + (len({row['product_id'] for row in missing}) if count['workflow']=='back_front' else 0)
        if self.repository.line_count(connection,actor,count['id']) + added_lines > MAX_LINES:
            return None
        if any(row['base_unit'] not in ('each','g','kg') for row in missing):
            return None
        updates = []
        packages = PackageRepository()
        for product_id in sorted(existing_ids):
            old,current = snapshot_products[product_id],current_products[product_id]
            refresh_references = not old['observed']
            container_amount = current['container_amount'] if refresh_references else old['container_amount']
            weight_per_each_kg = (current['weight_per_each_kg'] if refresh_references
                                  or (old['weight_per_each_kg'] is None and current['weight_per_each_kg'] is not None)
                                  else old['weight_per_each_kg'])
            package_snapshot = old['packages']
            if refresh_references and old['product_version'] != current['product_version']:
                package_snapshot = packages.packages(connection,actor.business_id,product_id,active_only=True)
            if (old['name'],old['sku'],old['product_version'],old['container_amount'],old['weight_per_each_kg'],old['packages']) != (
                    current['name'],current['sku'],current['product_version'],container_amount,weight_per_each_kg,package_snapshot):
                updates.append({'product_id':product_id,'name':current['name'],'sku':current['sku'],
                    'product_version':current['product_version'],'container_amount':container_amount,
                    'weight_per_each_kg':weight_per_each_kg,
                    'packages':package_snapshot,'references_changed':
                        (old['container_amount'],old['weight_per_each_kg'],old['packages']) !=
                        (container_amount,weight_per_each_kg,package_snapshot)})
        return {'full':full_scope,'missing':missing,'updates':updates}

    def detail(self, token, count_id):
        count_id = valid.identifier(count_id)
        with self.connect() as connection:
            actor = self.actor(connection,token)
            count = found(self.repository.count(connection,actor,count_id))
            current_hash = self.repository.fingerprint(self.repository.scope(connection,actor))
            changed = count['state'] in ('draft','review') and count['configuration_hash'] != current_hash
            reconciliation = self.reconciliation(connection,actor,count) if count['state']=='draft' and changed else None
            available = bool(reconciliation and reconciliation['missing'])
            refresh = bool(reconciliation and reconciliation['updates'])
            return {**self.repository.summary(connection,actor,count_id), 'configurationChanged':changed,
                    'catalogProductsAvailable':available,'catalogRefreshAvailable':refresh}

    def include_catalog(self, token, count_id, fields):
        count_id = valid.identifier(count_id)
        version = valid.version(fields.get('version'))
        def change(connection, actor):
            count = found(self.repository.count(connection,actor,count_id,lock=True))
            valid.current(count,version)
            if count['state'] != 'draft':
                conflict('Only a draft count can include newly available catalog products.')
            before = self.repository.summary(connection,actor,count_id)
            reconciliation = self.reconciliation(connection,actor,count,lock=True)
            if reconciliation is None:
                conflict('The existing count scope changed. Cancel it and start a fresh count.')
            missing, updates = reconciliation['missing'],reconciliation['updates']
            if missing:
                product_ids = {row['product_id'] for row in missing}
                self.repository.ensure_listings(connection,actor,product_ids)
                self.repository.append_scope(connection,actor,count_id,missing,count['workflow'])
            if updates:
                self.repository.reconcile_products(connection,actor,count_id,updates)
            if missing or updates:
                self.repository.update_configuration(connection,count_id,self.repository.fingerprint(reconciliation['full']))
            result = {**self.repository.summary(connection,actor,count_id),
                      'configurationChanged':False,'catalogProductsAvailable':False,'catalogRefreshAvailable':False,
                      'addedProducts':len({row['product_id'] for row in missing}),'refreshedProducts':len(updates),
                      'addedLines':len(missing) + (len({row['product_id'] for row in missing}) if count['workflow']=='back_front' else 0)}
            return count_id,before,result
        return self.write(token,fields,'counts.submit','count.catalog-included',[count_id,version],change)

    def enable_two_pass(self, token, count_id, fields):
        count_id = valid.identifier(count_id)
        version = valid.version(fields.get('version'))
        if fields.get('existingAmounts') != 'back_stock_only':
            valid.invalid('Confirm that existing amounts are back stock only.')
        def change(connection, actor):
            count = found(self.repository.count(connection,actor,count_id,lock=True))
            valid.current(count,version)
            if count['state'] != 'draft' or count['workflow'] != 'single':
                conflict('Only a legacy single-pass draft can be changed to two-pass counting.')
            areas = self.repository.area_counts(connection,actor,count_id)
            product_count = len(self.repository.product_ids(connection,actor,count_id))
            if set(areas) != {'single'}:
                conflict('This count has mixed observation areas and cannot be changed safely.')
            if sum(areas.values()) + product_count > MAX_LINES:
                conflict('This count would have too many locations after adding front partials.')
            current_scope = self.repository.scope(connection,actor)
            if count['configuration_hash'] != self.repository.fingerprint(current_scope):
                conflict('Products, container references or shelves changed during this count. Cancel it and start a fresh count.')
            totals = self.repository.totals(connection,actor,count_id)
            for row in totals:
                if (row['previous_quantity'],row['previous_count_id'],row['previous_stock_version']) != (row['current_quantity'],row['current_count_id'],row['current_stock_version']):
                    conflict('Posted inventory changed since this count began. Cancel it and count against the latest inventory.')
            before = self.repository.summary(connection,actor,count_id)
            self.repository.enable_two_pass(connection,actor,count_id)
            return count_id,before,self.repository.summary(connection,actor,count_id)
        return self.write(token,fields,'counts.approve','count.two-pass-enabled',
                          [count_id,version,'back_stock_only'],change)

    def lines(self, token, count_id, *, query='', after=None, shelf='', missing=False):
        count_id = valid.identifier(count_id)
        query,_ = valid.page(query,None)
        after = valid.product_cursor(after)
        shelf = shelf_filter(shelf)
        if type(missing) is not bool:
            valid.invalid('Choose all entries or not-counted entries.')
        with self.connect() as connection:
            actor = self.actor(connection,token)
            found(self.repository.count(connection,actor,count_id))
            return self.repository.lines(connection,actor,count_id,query,after,shelf,missing)

    def line(self, token, count_id, line_id):
        count_id,line_id = valid.identifier(count_id),valid.identifier(line_id)
        with self.connect() as connection:
            actor = self.actor(connection,token)
            found(self.repository.count(connection,actor,count_id))
            return observation(found(self.repository.line(connection,actor,count_id,line_id)))

    def save(self, token, count_id, line_id, fields):
        count_id,line_id = valid.identifier(count_id),valid.identifier(line_id)
        version = valid.version(fields.get('version'))
        def change(connection, actor):
            count = found(self.repository.count(connection,actor,count_id,lock=True))
            if count['state'] != 'draft':
                conflict('This count is no longer editable. Reload its current status.')
            line = found(self.repository.line(connection,actor,count_id,line_id))
            valid.current(line,version)
            quantity,entry,quantity_kg = measured.measurement(fields.get('entry'),line)
            before = observation(line)
            self.repository.save_line(connection,actor,count_id,line_id,quantity,quantity_kg,entry)
            return count_id,before,{'line':observation(self.repository.line(connection,actor,count_id,line_id)),
                                   'count':self.repository.summary(connection,actor,count_id)}
        return self.write(token,fields,'counts.submit','count.observed',[count_id,line_id,version,fields.get('entry')],change)

    def assign_shelf(self, token, count_id, line_id, fields):
        from .shelf_assignment import assign_shelf
        return assign_shelf(self,token,count_id,line_id,fields)

    def comparisons(self, token, count_id, *, query='', after=None):
        count_id = valid.identifier(count_id)
        query,_ = valid.page(query,None)
        after = valid.product_cursor(after)
        with self.connect() as connection:
            actor = self.actor(connection,token)
            found(self.repository.count(connection,actor,count_id))
            return self.repository.comparisons(connection,actor,count_id,query,after)

    def ready(self, connection, actor, count):
        if count['configuration_hash'] != self.repository.fingerprint(self.repository.scope(connection,actor)):
            conflict('Products, container references or shelves changed during this count. An approver must cancel it and start a fresh count.')
        if self.repository.invalid_shape(connection,actor,count['id']):
            conflict('This count is missing required back or front locations. Cancel it and start a fresh count.')
        totals = self.repository.totals(connection,actor,count['id'])
        if not totals or any(row['missing'] for row in totals):
            conflict('Count every location before submitting. Confirm zero for items with none remaining.')
        for row in totals:
            measured.bounded_total(row['quantity'])
            if (row['previous_quantity'],row['previous_count_id'],row['previous_stock_version']) != (row['current_quantity'],row['current_count_id'],row['current_stock_version']):
                conflict('Posted inventory changed since this count began. Cancel it and count against the latest inventory.')
        return totals

    def transition(self, token, count_id, action, fields):
        count_id = valid.identifier(count_id)
        version = valid.version(fields.get('version'))
        if action not in ('review','post','reopen','cancel'):
            valid.invalid('Choose a valid count action.')
        capability = 'counts.submit' if action == 'review' else 'counts.approve'
        def change(connection, actor):
            count = found(self.repository.count(connection,actor,count_id,lock=True))
            valid.current(count,version)
            allowed = {'review':('draft',),'post':('review',),'reopen':('review',),'cancel':('draft','review')}
            if count['state'] not in allowed[action]:
                conflict('This count changed state. Reload before continuing.')
            before = self.repository.summary(connection,actor,count_id)
            if action in ('review','post'):
                totals = self.ready(connection,actor,count)
            if action == 'post':
                self.repository.post(connection,actor,count,totals)
            else:
                self.repository.transition(connection,actor,count_id,{'review':'review','reopen':'draft','cancel':'cancelled'}[action])
            return count_id,before,self.repository.summary(connection,actor,count_id)
        return self.write(token,fields,capability,'count.'+action,[count_id,version],change)

    def history(self, token, *, after=None):
        after = valid.identifier(after) if after else None
        with self.connect() as connection:
            return self.repository.history(connection,self.actor(connection,token),after)

    def stock(self, token, *, query='', after=None, shelf=''):
        query,_ = valid.page(query,None)
        after = valid.product_cursor(after)
        shelf = shelf_filter(shelf)
        with self.connect() as connection:
            actor = self.actor(connection,token)
            return self.repository.stock(connection,actor,query,after,shelf)

    def stock_detail(self, token, product_id, *, after=None):
        product_id = valid.identifier(product_id)
        after = valid.identifier(after) if after else None
        with self.connect() as connection:
            actor = self.actor(connection,token)
            items = self.repository.stock(connection,actor,product_id=product_id)['items']
            item = found(items[0] if items else None)
            return {**item,'locations':self.repository.stock_locations(connection,actor,product_id,item['countId'],after) if item['countId'] else {'items':[],'nextCursor':None}}

    @staticmethod
    def _stock_fingerprint(store_id, balances):
        state = [[str(row['product_id']),str(row['base_unit']),str(row['quantity']),row['version']]
                 for row in balances]
        return hashlib.sha256(json.dumps([store_id,state],separators=(',',':')).encode()).hexdigest()

    def reset_preview(self, token):
        with self.connect() as connection:
            actor = self.actor(connection,token)
            if actor.role != 'owner':
                raise IdentityError('forbidden','Only the business owner can reset stock.',reason='permission_denied')
            MovementRepository.lock_store(connection,actor)
            balances = self.repository.reset_balances(connection,actor)
            return {'storeId':actor.store_id,
                    'stockFingerprint':self._stock_fingerprint(actor.store_id,balances),
                    'productCount':len(balances),
                    'nonzeroProducts':sum(row['quantity'] != Decimal(0) for row in balances),
                    'openCountId':self.repository.open_count_id(connection,actor)}

    def reset_stock(self, token, fields):
        fingerprint = fields.get('stockFingerprint')
        if not isinstance(fingerprint,str) or not re.fullmatch(r'[0-9a-f]{64}',fingerprint):
            valid.invalid('Reload the stock reset preview before confirming.')
        if fields.get('confirmed') is not True:
            valid.invalid('Confirm the stock reset before continuing.')
        def change(connection, actor):
            balances = self.repository.reset_balances(connection,actor)
            current = self._stock_fingerprint(actor.store_id,balances)
            if current != fingerprint:
                conflict('Stock changed after this preview. Reload the reset preview and confirm again.','stale_record')
            open_count_id = self.repository.open_count_id(connection,actor)
            if open_count_id:
                conflict('Finish or cancel the open inventory count before resetting stock.')
            reset_id = str(uuid4())
            changed = sum(row['quantity'] != Decimal(0) for row in balances)
            for row in balances:
                MovementRepository().apply(connection,actor,product_id=str(row['product_id']),
                    base_unit=row['base_unit'],quantity_after=Decimal(0),kind='reset',source_id=reset_id)
            result = {'storeId':actor.store_id,'resetId':reset_id,
                      'resetProducts':len(balances),'changedProducts':changed}
            before = {'stockFingerprint':current,'productCount':len(balances),'nonzeroProducts':changed}
            return reset_id,before,result
        return self.write(token,fields,'inventory.view','stock.reset',
                          [fingerprint,True],change,owner_only=True)
