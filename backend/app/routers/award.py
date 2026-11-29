"""赛事收尾颁奖办理接口：批次提交、续办、更正、回执、工单与登记颁发。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services.award import award_service

router = APIRouter(prefix="/api/award", tags=["赛事收尾颁奖"])


def _result(payload: dict[str, Any]) -> ActionResult:
    return ActionResult(
        ok=bool(payload.get("ok")),
        message=str(payload.get("message", "")),
        entry={key: value for key, value in payload.items() if key not in {"ok", "message"}},
    )


class BatchSubmitPayload(BaseModel):
    event: str | int | None = None
    ranking_ids: list[int] = Field(default_factory=list)
    remark: str | None = None
    submitted_by: str | None = None


class BatchProcessPayload(BaseModel):
    item_ids: list[int] = Field(default_factory=list)


class CorrectPayload(BaseModel):
    item_id: int | None = None
    new_ranking_id: int | None = None
    old_team: str | None = None
    new_team: str | None = None
    reason: str | None = None


class FailPayload(BaseModel):
    reason: str | None = None


class IssuePayload(BaseModel):
    receipt_id: int | None = None


class OrderActionPayload(BaseModel):
    reason: str | None = None
    item_id: int | None = None


@router.get("/batches")
def list_batches(
    event: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    return award_service.list_batches(event=event, status=status)


@router.post("/batches")
def submit_batch(payload: BatchSubmitPayload) -> ActionResult:
    return _result(award_service.submit_batch(
        event=payload.event,
        ranking_ids=payload.ranking_ids,
        remark=payload.remark,
        submitted_by=payload.submitted_by or "赛事经理",
    ))


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int) -> dict[str, Any]:
    return award_service.get_batch(batch_id)


@router.post("/batches/{batch_id}/process")
def process_batch(batch_id: int, payload: BatchProcessPayload | None = None) -> ActionResult:
    return _result(award_service.process_batch(
        batch_id, (payload.item_ids if payload else None) or None,
    ))


@router.get("/batches/{batch_id}/receipts")
def list_receipts(batch_id: int, round_no: int | None = Query(default=None, alias="round")) -> dict[str, Any]:
    if round_no is None:
        return award_service.list_receipts(batch_id)
    return award_service.get_receipt(batch_id, round_no)


@router.post("/batches/{batch_id}/correct")
def correct_award(batch_id: int, payload: CorrectPayload) -> ActionResult:
    return _result(award_service.correct_award(
        batch_id,
        item_id=payload.item_id,
        new_ranking_id=payload.new_ranking_id,
        old_team=payload.old_team,
        new_team=payload.new_team,
        reason=payload.reason,
    ))


@router.get("/items")
def list_items(
    event: str | None = Query(default=None),
    batch_id: int | None = Query(default=None),
) -> dict[str, Any]:
    return award_service.list_items(event=event, batch_id=batch_id)


@router.get("/items/{item_id}")
def get_item(item_id: int) -> dict[str, Any]:
    return award_service.get_item(item_id)


@router.post("/items/{item_id}/fail")
def fail_item(item_id: int, payload: FailPayload | None = None) -> ActionResult:
    return _result(award_service.fail_item(item_id, payload.reason if payload else None))


@router.post("/items/{item_id}/issue")
def issue_item(item_id: int, payload: IssuePayload | None = None) -> ActionResult:
    return _result(award_service.issue_item(item_id, payload.receipt_id if payload else None))


@router.post("/certificates/{certificate_id}/issue")
def issue_by_certificate(certificate_id: int) -> ActionResult:
    return _result(award_service.issue_by_certificate(certificate_id))


@router.get("/orders")
def list_orders(
    event: str | None = Query(default=None),
    status: str | None = Query(default=None),
    needs_printing: bool | None = Query(default=None),
) -> dict[str, Any]:
    return award_service.list_orders(event=event, status=status, needs_printing=needs_printing)


@router.get("/orders/{order_id}")
def get_order(order_id: int) -> dict[str, Any]:
    return award_service.get_order(order_id)


@router.post("/orders/{order_id}/stop")
def stop_order(order_id: int, payload: OrderActionPayload | None = None) -> ActionResult:
    return _result(award_service.stop_order(order_id, payload.reason if payload else None))


@router.post("/orders/{order_id}/complete")
def complete_order(order_id: int) -> ActionResult:
    return _result(award_service.complete_order(order_id))


@router.post("/orders/{order_id}/retarget")
def retarget_order(order_id: int, payload: OrderActionPayload) -> ActionResult:
    if payload.item_id is None:
        return ActionResult(ok=False, message="复用停印工单需要提供 item_id")
    return _result(award_service.retarget_order(order_id, payload.item_id))


@router.post("/orders/{order_id}/return-waste")
def return_waste(order_id: int) -> ActionResult:
    return _result(award_service.return_waste(order_id))


@router.get("/pending-issues")
def pending_issues(event: str | None = Query(default=None)) -> dict[str, Any]:
    return award_service.pending_issues(event=event)


@router.get("/summary")
def summary(event: str | None = Query(default=None)) -> dict[str, Any]:
    return award_service.summary(event=event)
