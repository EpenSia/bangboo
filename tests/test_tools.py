import json

import pytest

from logic_core.tools import Tool, ToolError, ToolRegistry


def make_tool(name="t", func=lambda a: "ok", permission="free", **kw):
    return Tool(name=name, description="d", input_schema={"type": "object"}, func=func, permission=permission, **kw)


class Recorder:
    def __init__(self, approve=True):
        self.approve = approve
        self.asked, self.notified = [], []

    def approver(self, msg):
        self.asked.append(msg)
        return self.approve

    def notifier(self, msg):
        self.notified.append(msg)


def run(reg, name, args=None, rec=None):
    rec = rec or Recorder()
    return reg.execute(name, args or {}, rec.approver, rec.notifier), rec


def test_schemas_and_skip_none():
    reg = ToolRegistry()
    reg.register(make_tool("a"))
    reg.register(None)
    assert reg.schemas() == [{"name": "a", "description": "d", "input_schema": {"type": "object"}}]


def test_duplicate_name_rejected():
    reg = ToolRegistry()
    reg.register(make_tool("a"))
    with pytest.raises(ValueError):
        reg.register(make_tool("a"))


def test_free_tool_runs_without_asking():
    reg = ToolRegistry()
    reg.register(make_tool("a"))
    result, rec = run(reg, "a")
    assert result.content == "ok" and not result.is_error
    assert rec.asked == [] and rec.notified == []


def test_dict_result_becomes_json():
    reg = ToolRegistry()
    reg.register(make_tool("a", func=lambda a: {"기온": "3°C"}))
    result, _ = run(reg, "a")
    assert json.loads(result.content) == {"기온": "3°C"}


def test_tool_error_is_reported():
    def fail(_):
        raise ToolError("못 찾았어요")

    reg = ToolRegistry()
    reg.register(make_tool("a", func=fail))
    result, _ = run(reg, "a")
    assert result.is_error and result.content == "못 찾았어요"


def test_unexpected_exception_does_not_crash():
    reg = ToolRegistry()
    reg.register(make_tool("a", func=lambda a: 1 / 0))
    result, _ = run(reg, "a")
    assert result.is_error and "ZeroDivisionError" in result.content


def test_unknown_tool():
    result, _ = run(ToolRegistry(), "nope")
    assert result.is_error


def test_notify_tool_notifies_then_runs():
    reg = ToolRegistry()
    reg.register(make_tool("a", permission="notify", describe_action=lambda a: "실행할게요"))
    result, rec = run(reg, "a")
    assert rec.notified == ["실행할게요"] and result.content == "ok"


def test_approve_tool_denied_does_not_run():
    called = []
    reg = ToolRegistry()
    reg.register(make_tool("a", func=lambda a: called.append(1), permission="approve"))
    result, rec = run(reg, "a", rec=Recorder(approve=False))
    assert called == [] and len(rec.asked) == 1
    assert "허락하지 않아서" in result.content


def test_approve_tool_allowed_runs():
    reg = ToolRegistry()
    reg.register(make_tool("a", permission="approve"))
    result, rec = run(reg, "a", rec=Recorder(approve=True))
    assert result.content == "ok" and len(rec.asked) == 1
