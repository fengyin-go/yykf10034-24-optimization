"""跨模块数据流编排：定义至少 6 条跨模块数据流，每条流串联多个业务模块完成一个端到端业务场景。

数据流设计原则：
  - 每条流有明确的业务场景、触发条件和执行步骤
  - 数据流可以在 API 层面调用，也可以被业务动作链触发
  - 尽量复用已有的模块行为和 cross_module 函数
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.store import store
from app.services import service_for


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


# ═══════════════════════════════════════════════════════════════
# 数据流 1：完整轮次编排流程
# 场景：赛事经理确认一轮赛程，裁判登记并确认成绩，排名自动更新
# 步骤：确认赛程 → 登记成绩 → 确认成绩 → 排名自动更新
# ═══════════════════════════════════════════════════════════════
def flow_complete_tournament_round(params: str | None = None) -> dict[str, Any]:
    """完整轮次编排：确认赛程 + 登记成绩 + 确认成绩 → 排名自动更新"""
    steps: list[dict[str, Any]] = []
    schedule_service = service_for("schedule")
    score_service = service_for("score")

    if schedule_service is None or score_service is None:
        return {"error": "schedule 或 score 服务未注册", "steps": steps}

    # Step 1: 查找一个待确认赛程并确认
    schedules = store.rows("schedule")
    target_schedule = None
    for s in schedules:
        if s.get("status") == "待确认":
            target_schedule = s
            break

    if target_schedule is None:
        steps.append({"step": "确认赛程", "status": "skipped", "reason": "无待确认赛程"})
    else:
        entry, msg = schedule_service.run_action(int(target_schedule["id"]), "确认赛程")
        steps.append({
            "step": "确认赛程",
            "status": "ok" if entry else "fail",
            "entry_id": target_schedule["id"],
            "message": msg,
        })

    # Step 2: 查找关联赛程的成绩单并逐一确认
    schedule_name = str(target_schedule.get("对阵双方", "")) if target_schedule else ""
    scores = store.rows("score")
    confirmed_scores = 0
    for sc in scores:
        if sc.get("status") == "待确认":
            entry, msg = score_service.run_action(int(sc["id"]), "确认成绩")
            if entry:
                confirmed_scores += 1
                steps.append({
                    "step": f"确认成绩 #{sc['id']}",
                    "status": "ok",
                    "entry_id": sc["id"],
                    "message": msg,
                })

    if confirmed_scores == 0:
        steps.append({"step": "确认成绩", "status": "skipped", "reason": "无待确认成绩"})

    # Step 3: 读取排名统计结果
    rankings = store.rows("ranking")
    pending_rankings = [r for r in rankings if r.get("pending")]

    return {
        "flow": "complete_tournament_round",
        "description": "完整轮次编排流程：确认赛程 + 成绩确认 → 排名更新",
        "steps": steps,
        "summary": {
            "schedule_confirmed": target_schedule is not None,
            "scores_confirmed": confirmed_scores,
            "pending_rankings": len(pending_rankings),
        },
        "timestamp": _now(),
    }


# ═══════════════════════════════════════════════════════════════
# 数据流 2：完整申诉处理流程
# 场景：参赛队伍提交申诉 → 裁判受理 → 调查取证 → 裁决 → 修正成绩排名
# 步骤：受理申诉 → 冻结成绩 → 调查取证 → 宣布裁决 → 修正成绩排名
# ═══════════════════════════════════════════════════════════════
def flow_handle_protest_full(params: str | None = None) -> dict[str, Any]:
    """完整申诉处理：受理 → 调查 → 裁决 → 修正成绩排名"""
    steps: list[dict[str, Any]] = []
    protest_service = service_for("protest")

    if protest_service is None:
        return {"error": "protest 服务未注册", "steps": steps}

    # Step 1: 查找待受理申诉并受理
    protests = store.rows("protest")
    target_protest = None
    for p in protests:
        if p.get("status") == "待受理":
            target_protest = p
            break

    if target_protest is None:
        steps.append({"step": "受理申诉", "status": "skipped", "reason": "无待受理申诉"})
        return {"flow": "handle_protest_full", "steps": steps, "summary": {"result": "skipped"}}

    entry, msg = protest_service.run_action(int(target_protest["id"]), "受理申诉")
    steps.append({
        "step": "受理申诉",
        "status": "ok" if entry else "fail",
        "entry_id": target_protest["id"],
        "message": msg,
    })

    # Step 2: 调查取证
    entry, msg = protest_service.run_action(int(target_protest["id"]), "调查取证")
    steps.append({
        "step": "调查取证",
        "status": "ok" if entry else "fail",
        "entry_id": target_protest["id"],
        "message": msg,
    })

    # Step 3: 宣布裁决（改判）
    # 设置裁决结果
    target_protest["裁决结果"] = "改判：队伍A得分85，队伍B得分80"
    entry, msg = protest_service.run_action(int(target_protest["id"]), "宣布裁决")
    steps.append({
        "step": "宣布裁决",
        "status": "ok" if entry else "fail",
        "entry_id": target_protest["id"],
        "message": msg,
    })

    # Step 4: 检查修复后的状态
    frozen_scores = sum(
        1 for s in store.rows("score")
        if str(s.get("关联赛程", "")) == str(target_protest.get("关联赛程", ""))
    )
    steps.append({
        "step": "验证修复结果",
        "status": "ok",
        "detail": f"关联赛程有 {frozen_scores} 条成绩记录",
    })

    return {
        "flow": "handle_protest_full",
        "description": "完整申诉处理流程：受理→调查→裁决（改判）→修正成绩排名",
        "steps": steps,
        "summary": {
            "protest_id": target_protest["id"],
            "verdict": str(target_protest.get("裁决结果", "")),
            "linked_scores": frozen_scores,
        },
        "timestamp": _now(),
    }


# ═══════════════════════════════════════════════════════════════
# 数据流 3：队伍注册全流程
# 场景：队伍报名 → 审核资格 → 报到确认 → 同步参赛状态
# 步骤：审核资格 → 报到确认 → 同步队伍状态 → 创建排名记录
# ═══════════════════════════════════════════════════════════════
def flow_team_registration(params: str | None = None) -> dict[str, Any]:
    """队伍注册全流程：审核资格 + 报到确认 → 同步队伍状态 + 创建排名。"""
    steps: list[dict[str, Any]] = []
    team_service = service_for("team")
    checkin_service = service_for("team_checkin")

    if team_service is None or checkin_service is None:
        return {"error": "team 或 team_checkin 服务未注册", "steps": steps}

    # Step 1: 查找待审核队伍并审核
    teams = store.rows("team")
    target_team = None
    for t in teams:
        if t.get("status") == "待审核":
            target_team = t
            break

    if target_team is None:
        steps.append({"step": "审核资格", "status": "skipped", "reason": "无待审核队伍"})
    else:
        entry, msg = team_service.run_action(int(target_team["id"]), "审核资格")
        steps.append({
            "step": "审核资格",
            "status": "ok" if entry else "fail",
            "entry_id": target_team["id"],
            "team_name": str(target_team.get("队伍名称", "")),
            "message": msg,
        })

    # Step 2: 查找关联报到单并确认报到
    team_name = str(target_team.get("队伍名称", "")) if target_team else ""
    checkins = store.rows("team_checkin")
    target_checkin = None
    for c in checkins:
        if team_name.casefold() in str(c.get("队伍名称", "")).casefold():
            target_checkin = c
            break

    if target_checkin is None:
        steps.append({"step": "确认报到", "status": "skipped", "reason": f"队伍「{team_name}」无报出单"})
    else:
        entry, msg = checkin_service.run_action(int(target_checkin["id"]), "确认报到")
        steps.append({
            "step": "确认报到",
            "status": "ok" if entry else "fail",
            "entry_id": target_checkin["id"],
            "message": msg,
        })

    # Step 3: 检查队伍状态更新
    updated_team = store.find("team", int(target_team["id"])) if target_team else None
    if updated_team:
        steps.append({
            "step": "验证队伍状态",
            "status": "ok",
            "team_status": str(updated_team.get("审核状态", "")),
        })

    return {
        "flow": "team_registration",
        "description": "队伍注册全流程：审核资格 → 报到确认 → 同步参赛状态",
        "steps": steps,
        "summary": {
            "team_qualified": updated_team is not None,
            "checked_in": target_checkin is not None,
        },
        "timestamp": _now(),
    }


# ═══════════════════════════════════════════════════════════════
# 数据流 4：场地预定冲突检测
# 场景：赛前场地预定 → 检测赛程冲突 → 无冲突放行 / 有冲突告警
# 步骤：选择场地 → 预定 → 冲突扫描 → 结果汇总
# ═══════════════════════════════════════════════════════════════
def flow_venue_booking_check(params: str | None = None) -> dict[str, Any]:
    """场地预定冲突检测：预定场地 → 扫描赛程冲突 → 标记异常。"""
    steps: list[dict[str, Any]] = []
    venue_service = service_for("venue")

    if venue_service is None:
        return {"error": "venue 服务未注册", "steps": steps}

    # Step 1: 查找可用场地并预定
    venues = store.rows("venue")
    target_venue = None
    for v in venues:
        if v.get("status") == "可用":
            target_venue = v
            break

    if target_venue is None:
        steps.append({"step": "预定场地", "status": "skipped", "reason": "无可用场地"})
        return {"flow": "venue_booking_check", "steps": steps, "summary": {"result": "skipped"}}

    entry, msg = venue_service.run_action(int(target_venue["id"]), "预定场地")
    steps.append({
        "step": "预定场地",
        "status": "ok" if entry else "fail",
        "venue_id": target_venue["id"],
        "venue_name": str(target_venue.get("场地名称", "")),
        "message": msg,
    })

    # Step 2: 扫描冲突赛程
    venue_name = str(target_venue.get("场地名称", ""))
    booking_date = str(target_venue.get("预定日期", ""))
    schedules = store.rows("schedule")
    conflict_list: list[str] = []
    for s in schedules:
        if venue_name.casefold() in str(s.get("比赛场地", "")).casefold() and s.get("abnormal"):
            conflict_list.append(f"赛程 #{s['id']} - {s.get('对阵双方', '')}")

    steps.append({
        "step": "冲突扫描",
        "status": "warning" if conflict_list else "ok",
        "conflicts": conflict_list,
        "conflict_count": len(conflict_list),
    })

    return {
        "flow": "venue_booking_check",
        "description": "场地预定冲突检测：预定 → 扫描赛程 → 标记异常",
        "steps": steps,
        "summary": {
            "venue": venue_name,
            "date": booking_date,
            "conflicts_found": len(conflict_list),
        },
        "timestamp": _now(),
    }


# ═══════════════════════════════════════════════════════════════
# 数据流 5：兴奋剂调查全流程
# 场景：检测单提交 → 审核异常 → 冻结排名 → 发起复查
# 步骤：审核结果 → 冻结排名 → 发起复查 → 最终结果
# ═══════════════════════════════════════════════════════════════
def flow_doping_investigation(params: str | None = None) -> dict[str, Any]:
    """兴奋剂调查：审核异常 → 冻结合排名 → 发起复查。"""
    steps: list[dict[str, Any]] = []
    doping_service = service_for("doping")

    if doping_service is None:
        return {"error": "doping 服务未注册", "steps": steps}

    # Step 1: 设置一个检测结果为异常并审核
    dopings = store.rows("doping")
    target_doping = None
    for d in dopings:
        if d.get("status") == "待审核":
            target_doping = d
            break

    if target_doping is None:
        steps.append({"step": "审核检测", "status": "skipped", "reason": "无待审核检测"})
        return {"flow": "doping_investigation", "steps": steps, "summary": {"result": "skipped"}}

    # 设置为异常结果
    target_doping["检测结果"] = "阳性异常"
    entry, msg = doping_service.run_action(int(target_doping["id"]), "审核结果")
    steps.append({
        "step": "审核结果（异常）",
        "status": "ok" if entry else "fail",
        "doping_id": target_doping["id"],
        "result": str(target_doping.get("检测结果", "")),
        "message": msg,
    })

    # Step 2: 检查排名冻结状态
    team_name = str(target_doping.get("受检队伍", ""))
    rankings = store.rows("ranking")
    frozen_rankings = [
        r for r in rankings
        if team_name.casefold() in str(r.get("队伍名称", "")).casefold() and r.get("abnormal")
    ]
    steps.append({
        "step": "检查排名冻结",
        "status": "ok" if frozen_rankings else "warning",
        "frozen_count": len(frozen_rankings),
    })

    # Step 3: 发起复查
    entry, msg = doping_service.run_action(int(target_doping["id"]), "发起复查")
    steps.append({
        "step": "发起复查",
        "status": "ok" if entry else "fail",
        "message": msg,
    })

    return {
        "flow": "doping_investigation",
        "description": "兴奋剂调查：审核异常 → 冻结排名 → 发起复查",
        "steps": steps,
        "summary": {
            "doping_id": target_doping["id"],
            "team": team_name,
            "frozen_rankings": len(frozen_rankings),
        },
        "timestamp": _now(),
    }


# ═══════════════════════════════════════════════════════════════
# 数据流 6：成绩排名批量同步
# 场景：批量确认成绩 → 批量重新计算排名 → 生成最终排名
# 步骤：扫描待确认成绩 → 逐一确认 → 验证排名数据
# ═══════════════════════════════════════════════════════════════
def flow_score_to_ranking_sync(params: str | None = None) -> dict[str, Any]:
    """成绩排名同步：批量确认成绩 → 批量更新排名 → 检查待确认排名。"""
    steps: list[dict[str, Any]] = []
    score_service = service_for("score")

    if score_service is None:
        return {"error": "score 服务未注册", "steps": steps}

    # Step 1: 批量确认所有待确认成绩
    scores = store.rows("score")
    pending_scores = [s for s in scores if s.get("status") == "待确认"]
    confirmed_count = 0

    for sc in pending_scores:
        entry, msg = score_service.run_action(int(sc["id"]), "确认成绩")
        if entry:
            confirmed_count += 1
            steps.append({
                "step": f"确认成绩 #{sc['id']}",
                "status": "ok",
                "team": str(sc.get("队伍名称", "")),
                "score": str(sc.get("得分值", "")),
            })

    if confirmed_count == 0:
        steps.append({"step": "确认成绩", "status": "skipped", "reason": "无待确认成绩"})

    # Step 2: 检查排名待确认状态
    rankings = store.rows("ranking")
    pending_rankings = [r for r in rankings if r.get("pending")]
    steps.append({
        "step": "检查排名更新",
        "status": "ok",
        "total_rankings": len(rankings),
        "pending_rankings": len(pending_rankings),
    })

    return {
        "flow": "score_to_ranking_sync",
        "description": "成绩排名同步：批量确认成绩 → 重新计算排名 → 生成最新积分",
        "steps": steps,
        "summary": {
            "scores_confirmed": confirmed_count,
            "total_scores": len(scores),
            "pending_rankings": len(pending_rankings),
        },
        "timestamp": _now(),
    }


# ═══════════════════════════════════════════════════════════════
# 数据流 7：比赛日编排全流程
# 场景：比赛日操作 - 确认赛程 + 场地检查 + 裁判确认 + 直播确认
# 步骤：确认所有待确认赛程 → 扫描场地冲突 → 确认裁判排班 → 确认直播
# ═══════════════════════════════════════════════════════════════
def flow_match_day_orchestration(params: str | None = None) -> dict[str, Any]:
    """比赛日编排：确认赛程 + 场地检查 + 裁判确认 + 直播确认。"""
    steps: list[dict[str, Any]] = []
    schedule_service = service_for("schedule")
    referee_service = service_for("referee")
    broadcast_service = service_for("broadcast")
    venue_service = service_for("venue")

    # Step 1: 批量确认赛程
    confirmed_schedules = 0
    if schedule_service:
        schedules = store.rows("schedule")
        for s in schedules:
            if s.get("status") == "待确认":
                entry, _ = schedule_service.run_action(int(s["id"]), "确认赛程")
                if entry:
                    confirmed_schedules += 1
    steps.append({
        "step": "确认赛程",
        "status": "ok",
        "count": confirmed_schedules,
    })

    # Step 2: 确认裁判排班
    confirmed_referees = 0
    if referee_service:
        referees = store.rows("referee")
        for r in referees:
            if r.get("status") == "待排班":
                entry, _ = referee_service.run_action(int(r["id"]), "确认排班")
                if entry:
                    confirmed_referees += 1
    steps.append({
        "step": "确认裁判排班",
        "status": "ok",
        "count": confirmed_referees,
    })

    # Step 3: 确认直播
    confirmed_broadcasts = 0
    if broadcast_service:
        broadcasts = store.rows("broadcast")
        for b in broadcasts:
            if b.get("status") == "待确认":
                entry, _ = broadcast_service.run_action(int(b["id"]), "确认直播")
                if entry:
                    confirmed_broadcasts += 1
    steps.append({
        "step": "确认直播",
        "status": "ok",
        "count": confirmed_broadcasts,
    })

    # Step 4: 场地冲突扫描
    venues = store.rows("venue")
    booked_venues = [v for v in venues if v.get("status") == "已预定"]
    steps.append({
        "step": "场地检查",
        "status": "ok",
        "booked": len(booked_venues),
    })

    return {
        "flow": "match_day_orchestration",
        "description": "比赛日编排：赛程确认 + 裁判排班 + 直播确认 + 场地检查",
        "steps": steps,
        "summary": {
            "schedules_confirmed": confirmed_schedules,
            "referees_assigned": confirmed_referees,
            "broadcasts_ready": confirmed_broadcasts,
        },
        "timestamp": _now(),
    }


# ═══════════════════════════════════════════════════════════════
# 数据流 8：赛事闭幕归档
# 场景：赛事结束 → 确认最终排名 → 批量制证 → 颁奖办理 → 归档
# 步骤：公布最终排名 → 按届提交制证批次 → 出印交付 → 赛事闭幕
# ═══════════════════════════════════════════════════════════════
def flow_tournament_closeout(params: str | None = None) -> dict[str, Any]:
    """赛事闭幕归档：最终排名 → 按届批量制证 → 颁奖办理 → 赛事闭幕。"""
    steps: list[dict[str, Any]] = []
    ranking_service = service_for("ranking")
    event_service = service_for("event")

    # Step 1: 按一届赛事提交制证，只取本届“已确认”排名，跨赛事排名在这里被服务层拦下
    from app.services.award import award_service

    target_events = [
        e for e in store.rows("event")
        if e.get("status") == "进行中"
        and any(
            str(r.get("关联赛事", "")) == str(e.get("赛事名称", ""))
            and str(r.get("status", "")) == "已确认"
            for r in store.rows("ranking")
        )
    ]
    batches: list[dict[str, Any]] = []
    for event in target_events:
        event_name = str(event.get("赛事名称", ""))
        if award_service.list_batches(event=event_name)["items"]:
            steps.append({
                "step": f"制证批次「{event_name}」",
                "status": "skipped",
                "reason": "本届已有颁奖批次，请到颁奖办理里续办或更正",
            })
            continue
        submitted = award_service.submit_batch(event=event_name)
        if not submitted.get("ok"):
            steps.append({
                "step": f"制证批次「{event_name}」",
                "status": "fail",
                "message": submitted.get("message", ""),
            })
            continue
        processed = award_service.process_batch(submitted["batch"]["id"])
        batches.append({
            "event": event_name,
            "batch_id": submitted["batch"]["id"],
            "items": len(submitted["items"]),
            "receipt_round": processed["receipt"]["回次"],
            "delivered": processed["receipt"]["已交付"],
            "review": processed["receipt"]["待复核"],
            "unprocessed": processed["receipt"]["未办理"],
        })
        steps.append({
            "step": f"制证批次「{event_name}」",
            "status": "ok",
            "batch_id": submitted["batch"]["id"],
            "message": submitted["message"],
        })

    if not batches:
        steps.append({"step": "批量制证", "status": "skipped", "reason": "没有需要办证的进行中赛事"})

    # Step 2: 制证完成后公布“已确认”排名；未确认的排名不参与闭幕
    published_rankings = 0
    if ranking_service:
        rankings = store.rows("ranking")
        for r in rankings:
            if r.get("status") == "已确认":
                entry, _ = ranking_service.run_action(int(r["id"]), "公布排名")
                if entry:
                    published_rankings += 1
    steps.append({
        "step": "公布排名",
        "status": "ok",
        "count": published_rankings,
    })

    # Step 3: 闭幕赛事
    closed_events = 0
    if event_service:
        events = store.rows("event")
        for e in events:
            if e.get("status") == "进行中":
                entry, _ = event_service.run_action(int(e["id"]), "闭幕归档")
                if entry:
                    closed_events += 1
    steps.append({
        "step": "赛事闭幕",
        "status": "ok",
        "count": closed_events,
    })

    return {
        "flow": "tournament_closeout",
        "description": "赛事闭幕：公布排名 → 按届批量制证 → 出印交付 → 赛事归档",
        "steps": steps,
        "summary": {
            "rankings_published": published_rankings,
            "batches": batches,
            "certificates_delivered": sum(b["delivered"] for b in batches),
            "events_closed": closed_events,
        },
        "timestamp": _now(),
    }


# ═══════════════════════════════════════════════════════════════
# 数据流注册表
# ═══════════════════════════════════════════════════════════════
FLOW_REGISTRY: dict[str, Any] = {
    "complete_tournament_round": flow_complete_tournament_round,
    "handle_protest_full": flow_handle_protest_full,
    "team_registration": flow_team_registration,
    "venue_booking_check": flow_venue_booking_check,
    "doping_investigation": flow_doping_investigation,
    "score_to_ranking_sync": flow_score_to_ranking_sync,
    "match_day_orchestration": flow_match_day_orchestration,
    "tournament_closeout": flow_tournament_closeout,
}


def execute_flow(flow_name: str, params: str | None = None) -> dict[str, Any]:
    """按名称执行数据流。"""
    flow_func = FLOW_REGISTRY.get(flow_name)
    if flow_func is None:
        return {"error": f"未知数据流：{flow_name}", "available": list(FLOW_REGISTRY.keys())}
    try:
        return flow_func(params)
    except Exception as exc:
        return {"error": f"数据流「{flow_name}」执行异常：{exc}", "flows": list(FLOW_REGISTRY.keys())}


def list_flows() -> list[dict[str, str]]:
    """返回所有可用数据流的列表及其描述。"""
    return [
        {"name": "complete_tournament_round", "desc": "完整轮次编排：确认赛程 + 成绩确认 → 排名更新"},
        {"name": "handle_protest_full", "desc": "完整申诉处理：受理 → 调查 → 裁决（改判）→ 修正"},
        {"name": "team_registration", "desc": "队伍注册全流程：审核资格 → 报到确认 → 同步状态"},
        {"name": "venue_booking_check", "desc": "场地冲突检测：预定 → 扫描赛程 → 标记异常"},
        {"name": "doping_investigation", "desc": "兴奋剂调查：审核异常 → 冻结排名 → 发起复查"},
        {"name": "score_to_ranking_sync", "desc": "成绩排名同步：批量确认 → 重新计算排名"},
        {"name": "match_day_orchestration", "desc": "比赛日编排：赛程 + 裁判 + 直播 + 场地联动"},
        {"name": "tournament_closeout", "desc": "赛事闭幕：公布排名 → 证书制作 → 归档"},
    ]