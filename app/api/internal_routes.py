#app/api/internal_routes.py
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.services import plan_service

router = APIRouter()
UNAVAILABLE = (plan_service.PlanCheckUnavailableError, SQLAlchemyError, RuntimeError)

class PlanUpdate(BaseModel):
    shop_domain: str
    plan: str

class ShopRedact(BaseModel):
    shop_domain: str

@router.put("/plan")
def update_plan(body: PlanUpdate) -> dict:
    try:
        plan = plan_service.validate_plan(body.plan)
        plan_service.set_plan(body.shop_domain, plan)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except UNAVAILABLE as e:
        raise HTTPException(503, "Could not save the plan.") from e
    return {"success": True, "plan": plan}

@router.post("/webhooks/shop-redact")
def shop_redact(body: ShopRedact) -> dict:
    try:
        plan_service.delete_shop_data(body.shop_domain)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except UNAVAILABLE as e:
        raise HTTPException(503, "Could not delete shop data.") from e
    return {"success": True}