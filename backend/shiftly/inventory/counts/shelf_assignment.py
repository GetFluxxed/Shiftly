"""Explicit first shelf assignment preserves the draft's measured evidence."""
from backend.shiftly.identity.contracts import IdentityError
from .. import validation as valid
from ..repository import InventoryRepository
from .repository import observation
from .shelf_assignment_repository import ShelfAssignmentRepository
from .service import conflict, found


def assign_shelf(service, token, count_id, line_id, fields):
    count_id, line_id = valid.identifier(count_id), valid.identifier(line_id)
    shelf_id = valid.identifier(fields.get('shelfId'))
    line_version = valid.version(fields.get('version'))
    count_version = valid.version(fields.get('countVersion'))

    def authorize(actor):
        if 'configuration.manage' not in actor.capabilities:
            raise IdentityError('forbidden', 'Shelf management access is required.', reason='permission_denied')

    def change(connection, actor):
        count = found(service.repository.count(connection, actor, count_id, lock=True))
        valid.current(count, count_version)
        if count['state'] != 'draft':
            conflict('Only an active draft count can assign a shelf.')
        line = found(service.repository.line(connection, actor, count_id, line_id))
        valid.current(line, line_version)
        if line['area'] not in ('back', 'single') or line['shelf_id'] is not None:
            conflict('Only an unassigned back-stock entry can be assigned here.')
        assignment = ShelfAssignmentRepository()
        product_ids, shelves = assignment.lock_configuration(connection, actor)
        shelf_name = found(shelves.get(shelf_id))
        # Use this locked scope for both validation and the resulting fingerprint.
        # A concurrently created catalog item must remain a future refresh.
        scope = service.repository.scope(connection, actor, product_ids)
        if count['configuration_hash'] != service.repository.fingerprint(scope):
            conflict('Refresh the count before assigning this shelf.')
        product_scope = [row for row in scope if row['product_id'] == line['product_id']]
        if len(product_scope) != 1 or product_scope[0]['shelf_id'] is not None:
            conflict('This product already has a shelf. Refresh the count.')
        before = observation(line)
        InventoryRepository().placement(connection, actor, shelf_id, str(line['product_id']), True)
        assignment.assign_line(connection, actor, count_id, line_id, shelf_id, shelf_name)
        updated_scope = [{**row, 'shelf_id': shelf_id, 'shelf_name': shelf_name}
                         if row['product_id'] == line['product_id'] else row for row in scope]
        service.repository.update_configuration(connection, count_id, service.repository.fingerprint(updated_scope))
        result = {'line': observation(service.repository.line(connection, actor, count_id, line_id)),
                  'count': service.repository.summary(connection, actor, count_id)}
        return line_id, before, result

    return service.write(token, fields, 'counts.submit', 'count.shelf-assigned',
                         [count_id, line_id, line_version, count_version, shelf_id], change, authorize=authorize)
