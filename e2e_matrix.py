# -*- coding: utf-8 -*-
"""场景矩阵端到端测试（Handoff 第二轮修复的深度验证）：

报告 A（auto_approve=true）——happy path 深断言：
  A1 生成至润色阶段 → UI 点击停止，测取消延迟
  A2 断言：被中断节点 cancelled 且 completed_at 非空；无 failed 节点
  A3 UI 点击继续生成 → 完成；断言已完成步骤未重跑（/pipeline 去重视图）、error_msg 为 null
  A4 场景D：DB 直接置 failed+error_msg → API resume → 断言 error_msg 立即清空且完成后仍为 null

报告 B（auto_approve=false）——HITL 门 + 慢步骤取消 + cancelled 重跑：
  B1 requirement_intake 阶段即停止（大纲确认门之前）
  B2 API resume → 必须停在 awaiting_approval（P0-2：research/draft 不得偷跑）
  B3 UI 截图审纲界面并点击「确认大纲并继续生成」
  B4 research_collect 运行中停止 → 测取消延迟（P2-5 慢步骤覆盖）
  B5 resume → de_ai_polish 运行中再次停止
  B6 cancelled 状态下 POST /rerun/de_ai_polish → 不再报"任务已被取消"（P0-1），推进至 completed

证据输出 e2e_screenshots/matrix/，汇总写入 summary.json（全部断言必须通过）。
"""
import asyncio
import json
import os
import sqlite3
import time

import httpx

API = "http://localhost:8000"
WEB = "http://localhost:5173"
SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "e2e_screenshots", "matrix")
os.makedirs(SHOTS, exist_ok=True)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend", "data", "dev.db")

USERNAME = "e2e_tester"
PASSWORD = "e2e-pass-2026"

summary = {"assertions": {}, "timing": {}, "details": {}, "errors": []}


def check(name, ok, detail=""):
    summary["assertions"][name] = bool(ok)
    print(f"[E2E] {'PASS' if ok else 'FAIL'}: {name} {detail}", flush=True)


async def api_login(client):
    await client.post(f"{API}/api/user/register", json={
        "username": USERNAME, "email": "e2e@test.com", "password": PASSWORD,
    })
    resp = await client.post(f"{API}/api/user/login", json={"username": USERNAME, "password": PASSWORD})
    resp.raise_for_status()
    return resp.json()["data"]["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


async def api_create(client, token, title, requirement, auto_approve):
    resp = await client.post(
        f"{API}/api/reports/generate",
        headers=auth(token),
        files={
            "title": (None, title),
            "requirement": (None, requirement),
            "mode": (None, "generate"),
            "auto_approve": (None, "true" if auto_approve else "false"),
            "auto_title": (None, "true"),
        },
    )
    resp.raise_for_status()
    data = resp.json()["data"]
    return int(data.get("task_id") or data.get("id"))


async def api_status(client, token, tid):
    r = await client.get(f"{API}/api/reports/{tid}", headers=auth(token))
    return r.json().get("data", {})


async def api_pipeline(client, token, tid):
    r = await client.get(f"{API}/api/reports/{tid}/pipeline", headers=auth(token))
    return r.json().get("data", {})


async def api_stop(client, token, tid):
    r = await client.post(f"{API}/api/reports/{tid}/stop", headers=auth(token))
    return r.status_code, r.json()


async def api_resume(client, token, tid):
    r = await client.post(f"{API}/api/reports/{tid}/resume", headers=auth(token))
    return r.status_code, r.json()


async def api_rerun(client, token, tid, step_id):
    r = await client.post(f"{API}/api/reports/{tid}/rerun/{step_id}", headers=auth(token))
    return r.status_code, r.json()


async def wait_status(client, token, tid, targets, timeout, interval=1.5):
    t0 = time.time()
    while time.time() - t0 < timeout:
        info = await api_status(client, token, tid)
        if info.get("status") in targets:
            return info.get("status"), time.time() - t0, info
        await asyncio.sleep(interval)
    return None, time.time() - t0, {}


async def wait_step_running(client, token, tid, step_ids, timeout, interval=2.0):
    """等待任一指定步骤进入 running；返回 (step_id, elapsed) 或 (None, elapsed)。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        pipe = await api_pipeline(client, token, tid)
        for s in pipe.get("steps", []):
            if s["id"] in step_ids and s.get("status") == "running":
                return s["id"], time.time() - t0
        await asyncio.sleep(interval)
    return None, time.time() - t0


def db_set_failed(tid, error_msg):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("UPDATE report_tasks SET status='failed', error_msg=? WHERE id=?", (error_msg, tid))
    conn.commit()
    conn.close()


# ---------------- 报告 A：happy path 深断言 ----------------

async def flow_a(client, token, page):
    print("[A] create report (auto_approve=true)", flush=True)
    tid = await api_create(
        client, token, "E2E矩阵A",
        "写一份关于钠离子电池产业化进展的简要报告，1200字左右，含技术特点、产业现状两章。",
        auto_approve=True,
    )
    summary["details"]["report_a_id"] = tid
    await page.goto(f"{WEB}/reports/{tid}", wait_until="domcontentloaded")
    await page.wait_for_timeout(3000)

    # 等到润色/初稿阶段运行中
    step, _ = await wait_step_running(client, token, tid, {"de_ai_polish", "draft_report"}, timeout=420)
    check("a_reach_late_step", step is not None, f"step={step}")
    if step is None:
        summary["errors"].append("A: never reached draft/polish")
        return None

    # 记录取消前已完成步骤时间戳（/pipeline 去重视图，修复旧脚本 dict 覆盖 bug）
    pre_pipe = await api_pipeline(client, token, tid)
    pre_completed = {s["id"]: s.get("completed_at") or s.get("started_at")
                     for s in pre_pipe.get("steps", []) if s.get("status") == "completed"}

    await page.screenshot(path=os.path.join(SHOTS, "a01-generating.png"), full_page=True)

    # UI 点击停止并计时
    stop_btn = page.locator("button:has-text('停止')").first
    if not await stop_btn.is_visible():
        check("a_stop_button_visible", False)
        return None
    t0 = time.time()
    await stop_btn.click()
    # 停止确认弹窗（Reports/Detail 均有 ConfirmDialog）
    try:
        confirm = page.locator("button:has-text('停止')").last
        await confirm.click(timeout=3000)
    except Exception:
        pass
    st, latency, _ = await wait_status(client, token, tid, {"cancelled", "failed"}, timeout=60, interval=0.5)
    summary["timing"]["a_cancel_latency_s"] = round(latency, 2)
    check("a_cancelled_within_10s", st == "cancelled" and latency <= 10, f"{latency:.1f}s status={st}")

    await page.wait_for_timeout(2500)
    await page.reload(wait_until="domcontentloaded")
    await page.wait_for_timeout(3000)
    await page.screenshot(path=os.path.join(SHOTS, "a02-cancelled.png"), full_page=True)

    # 节点级深断言：无 failed；running 节点清零；cancelled 节点 completed_at 非空
    pipe = await api_pipeline(client, token, tid)
    steps = pipe.get("steps", [])
    statuses = {s["id"]: s.get("status") for s in steps}
    check("a_no_failed_nodes", all(s.get("status") != "failed" for s in steps), json.dumps(statuses))
    check("a_no_running_nodes_left", all(s.get("status") != "running" for s in steps))
    cancelled_nodes = [s for s in steps if s.get("status") == "cancelled"]
    check("a_cancelled_nodes_have_completed_at",
          all(s.get("completed_at") for s in cancelled_nodes) and len(cancelled_nodes) >= 1,
          f"cancelled={[s['id'] for s in cancelled_nodes]}")

    # 继续生成按钮可见并点击
    resume_btn = page.locator("button:has-text('继续生成')").first
    vis = await resume_btn.is_visible()
    check("a_resume_button_visible", vis)
    if not vis:
        return tid
    await resume_btn.click()
    await page.wait_for_timeout(3000)

    final, dur, info = await wait_status(client, token, tid, {"completed", "failed"}, timeout=900, interval=4)
    summary["timing"]["a_resume_to_finish_s"] = round(dur, 1)
    check("a_resumed_to_completed", final == "completed", f"{dur:.0f}s")

    await page.reload(wait_until="domcontentloaded")
    await page.wait_for_timeout(4000)
    await page.screenshot(path=os.path.join(SHOTS, "a03-completed.png"), full_page=True)

    # 断点正确性：取消前已完成步骤的完成时间戳未变化（未重跑）
    post_pipe = await api_pipeline(client, token, tid)
    not_rerun = True
    for s in post_pipe.get("steps", []):
        if s["id"] in pre_completed and pre_completed[s["id"]]:
            now_ts = s.get("completed_at") or s.get("started_at")
            if now_ts != pre_completed[s["id"]]:
                not_rerun = False
                summary["errors"].append(f"A step {s['id']} rerun: {pre_completed[s['id']]} -> {now_ts}")
    check("a_completed_steps_not_rerun", not_rerun)

    check("a_error_msg_null_after_complete", info.get("error_msg") in (None, ""), repr(info.get("error_msg")))
    check("a_final_report_nonempty", bool(info.get("final_report_md")) and len(info["final_report_md"]) > 200)

    # ---- 场景 D：failed 恢复后 error_msg 清空 ----
    db_set_failed(tid, "模拟失败: LLM 调用超时（E2E场景D）")
    code, resp = await api_resume(client, token, tid)
    check("d_resume_failed_accepted", code == 200, f"HTTP {code}")
    info2 = await api_status(client, token, tid)
    check("d_error_msg_cleared_on_resume", info2.get("error_msg") in (None, ""), repr(info2.get("error_msg")))
    # 所有步骤已完成 → finalize 快速收尾
    final2, dur2, info3 = await wait_status(client, token, tid, {"completed", "failed"}, timeout=180, interval=2)
    check("d_recompleted", final2 == "completed", f"{dur2:.0f}s status={final2}")
    check("d_error_msg_null_after_complete", info3.get("error_msg") in (None, ""), repr(info3.get("error_msg")))
    return tid


# ---------------- 报告 B：HITL 门 + 慢步骤取消 + cancelled 重跑 ----------------

async def flow_b(client, token, page):
    print("[B] create report (auto_approve=false)", flush=True)
    tid = await api_create(
        client, token, "E2E矩阵B",
        "写一份关于液流电池储能技术的简要报告，1200字左右，含原理与前景两章。",
        auto_approve=False,
    )
    summary["details"]["report_b_id"] = tid

    # B1：尽早停止（requirement_intake 阶段，大纲确认门之前）
    await wait_status(client, token, tid, {"running", "planning"}, timeout=60, interval=0.5)
    await asyncio.sleep(2)
    code, _ = await api_stop(client, token, tid)
    check("b_stop_accepted", code == 200, f"HTTP {code}")
    st, lat, _ = await wait_status(client, token, tid, {"cancelled"}, timeout=60, interval=0.5)
    summary["timing"]["b_early_cancel_latency_s"] = round(lat, 2)
    check("b_early_cancelled", st == "cancelled", f"{lat:.1f}s")

    # B2：resume → 必须停在 awaiting_approval，不得一路跑完（P0-2 核心断言）
    code, resp = await api_resume(client, token, tid)
    check("b_resume_accepted", code == 200, f"HTTP {code}")
    deadline = time.time() + 420
    gate_reached = False
    leaked = False
    while time.time() < deadline:
        info = await api_status(client, token, tid)
        pipe = await api_pipeline(client, token, tid)
        smap = {s["id"]: s.get("status") for s in pipe.get("steps", [])}
        # 若 research/draft 在 outline 完成前即 completed/running 而状态不是 awaiting_approval → 跳门泄漏
        if info.get("status") == "awaiting_approval":
            gate_reached = True
            break
        if smap.get("research_collect") in ("running", "completed") or smap.get("draft_report") in ("running", "completed"):
            leaked = True
            break
        await asyncio.sleep(3)
    check("b_p0_hitl_gate_not_skipped", gate_reached and not leaked,
          f"gate={gate_reached} leaked={leaked}")
    if not gate_reached:
        summary["errors"].append("B: never reached awaiting_approval after resume")
        return None

    # B3：审纲 UI 截图 + 点击确认
    await page.goto(f"{WEB}/reports/{tid}", wait_until="domcontentloaded")
    await page.wait_for_timeout(5000)
    await page.screenshot(path=os.path.join(SHOTS, "b01-approval-gate.png"), full_page=True)
    approve_btn = page.locator("button:has-text('确认大纲并继续生成')").first
    vis = await approve_btn.is_visible()
    check("b_approve_button_visible", vis)
    if vis:
        await approve_btn.click()
        await page.wait_for_timeout(3000)
    else:
        # UI 兜底：直接 API 审批
        pipe = await api_pipeline(client, token, tid)
        outline = ""
        r = await client.get(f"{API}/api/reports/{tid}/artifacts", headers=auth(token))
        for art in r.json().get("data", []) or []:
            if art.get("step_id") == "outline_plan":
                vid = art.get("current_version_id") or art.get("id")
                rr = await client.get(f"{API}/api/reports/{tid}/artifacts/{art['id']}", headers=auth(token))
                outline = rr.json().get("data", {}).get("content", "")
                break
        await client.post(f"{API}/api/reports/{tid}/approve-outline",
                          headers=auth(token), json={"outline_content": outline or "# 大纲"})
    st, _, _ = await wait_status(client, token, tid, {"running"}, timeout=30, interval=1)
    check("b_approved_back_to_running", st == "running", f"status={st}")

    # B4：research_collect 运行中停止（慢步骤取消覆盖验证）
    step, _ = await wait_step_running(client, token, tid, {"research_collect"}, timeout=300)
    check("b_research_running", step == "research_collect")
    if step:
        await page.screenshot(path=os.path.join(SHOTS, "b02-research-running.png"), full_page=True)
        t0 = time.time()
        await api_stop(client, token, tid)
        st, lat, _ = await wait_status(client, token, tid, {"cancelled"}, timeout=90, interval=0.5)
        summary["timing"]["b_research_cancel_latency_s"] = round(lat, 2)
        # 慢步骤取消：抓取循环+流式中断应远小于整轮阻塞（原需等满整轮 LLM 响应）
        check("b_research_cancel_within_15s", st == "cancelled" and lat <= 15, f"{lat:.1f}s status={st}")
        pipe = await api_pipeline(client, token, tid)
        rc = next((s for s in pipe.get("steps", []) if s["id"] == "research_collect"), {})
        check("b_research_node_cancelled_with_ts",
              rc.get("status") == "cancelled" and bool(rc.get("completed_at")),
              f"status={rc.get('status')} completed_at={rc.get('completed_at')}")
        await page.wait_for_timeout(2000)
        await page.reload(wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)
        await page.screenshot(path=os.path.join(SHOTS, "b03-research-cancelled.png"), full_page=True)

    # B5：resume → 等到润色运行中再次停止（构造 cancelled 态重跑前提）
    code, _ = await api_resume(client, token, tid)
    check("b_resume2_accepted", code == 200)
    step, _ = await wait_step_running(client, token, tid, {"de_ai_polish"}, timeout=600)
    check("b_reach_polish", step == "de_ai_polish")
    if step:
        await api_stop(client, token, tid)
        st, lat, _ = await wait_status(client, token, tid, {"cancelled"}, timeout=60, interval=0.5)
        check("b_cancelled_at_polish", st == "cancelled", f"{lat:.1f}s")

    # B6：cancelled 状态下重跑步骤（P0-1 核心断言）
    code, resp = await api_rerun(client, token, tid, "de_ai_polish")
    check("c_rerun_cancelled_accepted_202", code == 202, f"HTTP {code}: {json.dumps(resp, ensure_ascii=False)[:120]}")
    st, _, info = await wait_status(client, token, tid, {"running"}, timeout=15, interval=0.5)
    check("c_rerun_progresses_to_running", st == "running",
          "不再报「任务已被取消，重跑未启动」" if st == "running" else f"status={info.get('status')}")
    await page.reload(wait_until="domcontentloaded")
    await page.wait_for_timeout(3000)
    await page.screenshot(path=os.path.join(SHOTS, "b04-rerun-running.png"), full_page=True)

    final, dur, info = await wait_status(client, token, tid, {"completed", "failed"}, timeout=600, interval=4)
    summary["timing"]["b_rerun_to_finish_s"] = round(dur, 1)
    check("c_rerun_finished_completed", final == "completed", f"{dur:.0f}s status={final}")
    check("c_error_msg_null", info.get("error_msg") in (None, ""), repr(info.get("error_msg")))

    await page.reload(wait_until="domcontentloaded")
    await page.wait_for_timeout(4000)
    await page.screenshot(path=os.path.join(SHOTS, "b05-completed.png"), full_page=True)
    return tid


async def main():
    async with httpx.AsyncClient(timeout=30) as client:
        token = await api_login(client)
        print("[E2E] logged in", flush=True)

        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = await pw.chromium.launch(headless=True)
            ctx = await browser.new_context(viewport={"width": 1920, "height": 1080})
            # 一次 UI 登录，两个页面共享会话
            page0 = await ctx.new_page()
            await page0.goto(f"{WEB}/login", wait_until="domcontentloaded")
            await page0.fill('input[placeholder*="用户名"], input[name="username"]', USERNAME)
            await page0.fill('input[type="password"]', PASSWORD)
            await page0.click('button:has-text("登录")')
            await page0.wait_for_timeout(3000)
            await page0.close()

            page_a = await ctx.new_page()
            page_b = await ctx.new_page()

            results = await asyncio.gather(
                flow_a(client, token, page_a),
                flow_b(client, token, page_b),
                return_exceptions=True,
            )
            for i, r in enumerate(results):
                if isinstance(r, Exception):
                    summary["errors"].append(f"flow {'AB'[i]} exception: {r}")
                    import traceback
                    traceback.print_exception(type(r), r, r.__traceback__)

            # 列表页收尾截图
            await page_a.goto(f"{WEB}/reports", wait_until="domcontentloaded")
            await page_a.wait_for_timeout(3000)
            await page_a.screenshot(path=os.path.join(SHOTS, "z-final-report-list.png"), full_page=True)
            await browser.close()

    passed = sum(1 for v in summary["assertions"].values() if v)
    total = len(summary["assertions"])
    summary["passed"] = f"{passed}/{total}"
    with open(os.path.join(SHOTS, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"[E2E] DONE {passed}/{total}", json.dumps(summary["assertions"], ensure_ascii=False), flush=True)
    print("[E2E] timing:", json.dumps(summary["timing"]), flush=True)
    if summary["errors"]:
        print("[E2E] errors:", json.dumps(summary["errors"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
