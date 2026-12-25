"""Check guarded D-0 results and measure synthetic requests without storing content."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from eden import deepseek, smoke
from eden.flash_budget import MODEL, OUTPUT, RATES, VERSION, Policy, price

ROOT = Path(__file__).resolve().parents[1]
DOCS = "https://api-docs.deepseek.com/zh-cn/"
SERVICE = "DeepSeek-V4.1-Flash-1214"


def capacity(n):
    _, miss, output = RATES["peak"]
    return ((1000000 // n) * 100 - OUTPUT * output) // miss


def measure(expected):
    rows = []
    original = httpx.MockTransport.handle_async_request

    async def capture(transport, req):
        wire = req.content
        body = json.loads(wire)
        assert body["model"] == MODEL and body["max_tokens"] == OUTPUT
        assert body["thinking"] == {"type": "disabled"} and body["stream"] is False
        assert body["response_format"] == {"type": "json_object"}
        assert [m["role"] for m in body["messages"]] == ["system", "user"]
        system, user = [len(m["content"].encode()) for m in body["messages"]]
        rows.append(
            {
                "wire_sha256": sha256(wire).hexdigest(),
                "wire_utf8": len(wire),
                "system_utf8": system,
                "user_utf8": user,
                "envelope_and_escaping_utf8": len(wire) - system - user,
            }
        )
        return await original(transport, req)

    with (
        TemporaryDirectory() as tmp,
        patch.object(httpx.MockTransport, "handle_async_request", capture),
        patch.object(
            httpx.AsyncHTTPTransport, "handle_async_request", side_effect=AssertionError
        ),
        patch.object(deepseek, "credential", side_effect=AssertionError),
    ):
        assert smoke.run(Path(tmp), Policy("dry", 1000000, 6)) == expected
    return rows


def check(out):
    def read(path):
        return json.loads(path.read_text())

    old = ROOT / "reports/p32d0"
    current = out / "final"
    dry = read(out / "smoke.json")
    assert dry == read(current / "smoke.json") == read(old / "smoke.json")
    assert read(current / "cases.json") == read(old / "cases.json")
    assert read(current / "results.json")["network_or_key_attempts"] == 0
    runs = read(current / "comparison.json")["runs"]
    for a, b in zip(read(old / "comparison.json")["runs"], runs, strict=True):
        for k in ("seconds", "baseline_seconds", "replay_seconds"):
            del a[k], b[k]
        assert a == b and b["sqlite"] == "ok" and b["foreign_key_errors"] == 0
        assert b["digest"] == b["replay_digest"] and b["adoptions"] == b["replay_hits"]
    assert len(runs) == 6
    before, reverse = read(out / "before_world.json")
    assert before["restarted_reserve"] and before["row"]["usage"] is None
    assert not reverse["restarted_reserve"] and reverse["blocks"] == ["input_bound"]
    for item in read(out / "after.json"):
        assert item["world_attached"] and item["adopted"] == 0
        assert item["confirmed"] == item["used"] == item["row"]["cost"] == 66040
        assert item["blocks"] == ["input_bound"] and not item["restarted_reserve"]
        assert item["row"]["valid"] == 0 and item["row"]["missing_split"] == 1
    assert deepseek.trusted_bound() is None
    assert RATES == {"peak": (4, 200, 800), "idle": (2, 100, 400)}
    assert MODEL == "deepseek-flash" and OUTPUT == 256 and capacity(5) == 98976

    def source(path, fact, gap, next_step):
        return {
            "checked": "2026-12-25",
            "version": SERVICE,
            "url": DOCS + path,
            "fact": fact,
            "gap": gap,
            "next_step": next_step,
        }

    chat = "api/create-chat-completion/"
    evidence = {
        "pricing": source(
            "quick_start/pricing/",
            "deepseek-flash 对应 "
            + SERVICE
            + "。旧请求名 deepseek-v4-flash 和 deepseek-v4-flash-vision-exp 仍可路由。高峰每百万命中/未命中/输出 0.04/2/8 元，空闲减半。",
            "版本、价格和时段可能变化，旧请求名不能证明响应名。",
            "执行前重查，缺节假日证据按高峰重算。",
        ),
        "response": source(
            chat,
            "请求支持 deepseek-flash，响应 model 是生成模型名字符串。",
            "无穷举的响应值和版本绑定保证。",
            "书面核实并审查映射，暂不扩展精确匹配。",
        ),
        "input": source(
            "quick_start/token_usage/",
            "提供文本 tokenizer，实际用量看 usage。",
            "缺版本绑定的聊天模板、角色、特殊标记、转义、服务端注入及截断计费保证。",
            "固定分词器与模板，依据完整规则逐笔复算并验证上界。",
        ),
        "output": source(
            chat,
            "max_tokens 限制生成长度。安全审核 token 在特定模式下计入 completion_tokens。",
            "未证明 256 覆盖所有计费输出和异常路径。",
            "确认审核、隐藏输出及截断计费上限。",
        ),
        "failure": source(
            chat,
            "有 length、aborted 等停止原因。",
            "超时、断连、取消、错误、无 usage 时最大费用未知。",
            "索取异常扣费规则、账单关联及结清方式。",
        ),
    }
    cases = []
    for i, (case, wire) in enumerate(zip(dry["cases"], measure(dry), strict=True), 1):
        assert wire["user_utf8"] == case["after_bytes"]
        cases.append(
            dict(
                index=i,
                scenario=case["case"],
                seed=case["seed"],
                minute=case["minute"],
                offline_pick=case["pick"],
                actor="A01",
                kind="decide",
                **wire,
                input_bound=None,
                output_limit=OUTPUT,
                maximum_microyuan=None,
                evidence=list(evidence),
                blocks=dry["block_reasons"] + ["最大计费输出和异常扣费未证实"],
            )
        )
    assert len(cases) == 5
    result = {
        "verified_at": "2026-12-25",
        "request_model": MODEL,
        "service_version": SERVICE,
        "response_model_verified": None,
        "local_exact_response": MODEL,
        "contract": VERSION,
        "prompt": deepseek.PROMPT,
        "output": deepseek.CONTRACT,
        "roles": ["system", "user"],
        "thinking": "disabled",
        "stream": False,
        "response_format": "json_object",
        "rates_hundredth_microyuan_per_token": RATES,
        "capacity_only_per_request": capacity(len(cases)),
        "maximum_total_microyuan": None,
        "synthetic_only": {
            "input": 1500,
            "output": 6,
            "estimate_each_microyuan": price(
                {"prompt_tokens": 1500, "completion_tokens": 6, "total_tokens": 1506},
                "peak",
            )[0],
            "total_microyuan": dry["stage"]["estimated"],
        },
        "future": {
            "planned": 5,
            "first_indices": [1],
            "stop_after_first": True,
            "require_manual_review": True,
            "max_dispatches": 6,
            "max_microyuan": 1000000,
            "concurrency": 1,
            "automatic_retries": 0,
            "all_other_decisions_and_plans": "local",
        },
        "paid_authorized": False,
        "authorized_dispatches": 0,
        "send_locked": True,
        "supplier_evidence_complete": False,
        "network_or_key_attempts": 0,
        "real_requests": dry["real_requests"],
        "real_microyuan": dry["real_microyuan"],
        "regression": {
            "baseline": "fba8002/reports/p32d0",
            "all_six_equal_except_times": True,
            "replay_hits": sum(x["replay_hits"] for x in runs),
        },
        "evidence": evidence,
        "requests": cases,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("需要启用断言")
    check(Path(sys.argv[1]))
