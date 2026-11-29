"""Native daily manager checklist adapter."""
import psycopg
from fastapi import APIRouter, Depends, Request

from backend.shiftly.core.dependencies import AppContext, get_app_context
from backend.shiftly.core.http import call, same_origin
from backend.shiftly.core.native import error_response, native_token, unavailable
from backend.shiftly.core.request import RequestBodyError, bounded_json
from backend.shiftly.identity.contracts import IdentityError

router = APIRouter(prefix="/api/mobile/checklists")


async def dispatch(request, operation, *arguments, max_body=None):
    try:
        token = native_token(request)
        if max_body is not None:
            same_origin(request)
            fields = await bounded_json(request, max_body=max_body, invalid_message="Invalid checklist request.")
            return await call(operation, token, fields)
        return await call(operation, token, *arguments)
    except IdentityError as error:
        return error_response(error)
    except (RequestBodyError, ValueError, TypeError, UnicodeError, RecursionError):
        return error_response(IdentityError("invalid", "Invalid checklist request."))
    except (psycopg.Error, RuntimeError):
        return unavailable()


@router.get("/day")
async def day(request: Request, context: AppContext = Depends(get_app_context)):
    return await dispatch(request, context.services.checklists.day, request.query_params.get("date"))


@router.api_route("/daily", methods=["GET", "POST"])
async def daily(request: Request, context: AppContext = Depends(get_app_context)):
    service = context.services.checklists
    if request.method == "POST":
        return await dispatch(request, service.save, max_body=180_000)
    return await dispatch(request, service.daily, request.query_params.get("date"), request.query_params.get("walkthrough"))


@router.post("/daily/complete")
async def complete(request: Request, context: AppContext = Depends(get_app_context)):
    return await dispatch(request, context.services.checklists.complete, max_body=4_000)


@router.get("/reports")
async def reports(request: Request, context: AppContext = Depends(get_app_context)):
    return await dispatch(request, context.services.checklists.reports, request.query_params.get("cursor"))


@router.get("/reports/{report_id}")
async def report(report_id: str, request: Request, context: AppContext = Depends(get_app_context)):
    return await dispatch(request, context.services.checklists.report, report_id)
