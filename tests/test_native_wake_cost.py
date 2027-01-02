"""Exact source reuse across the public normal wake, not across wakes."""

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import WakeResult
from tests.test_native_review_current import Host
from tests.test_native_current_work import blocker


def test_public_wake_reuses_exact_source_and_object_but_not_mutable_facts() -> None:
    host = Host()
    captured: list[ConnectorCurrentReader] = []
    source_url = host.src + host.base + "/AGENTS.md"
    object_path = "/git/commits/" + host.head
    object_url = host.root + object_path

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected and isinstance(writer.reader, ConnectorCurrentReader)
        reader = writer.reader
        captured.append(reader)
        counts = [host.native_reads.count(url) for url in (source_url, object_url)]
        assert all(count > 0 for count in counts)
        reader.read_source(host.base, "AGENTS.md")
        reader.read_object(object_path)
        assert [host.native_reads.count(url) for url in (source_url, object_url)] == counts

        assert not reader.comments(2)
        host.declarations[2] = (blocker(2, 99, "Blocked by: #1"),)
        assert reader.comments(2) == host.declarations[2]
        host.base = host.head
        assert reader.governance().revision == host.head

    run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=lambda *_: False,
        perform=perform,
        review_sources=host.source,
    )
    assert len(captured) == 1 and not host.calls
    # A retained reader cannot carry the previous invocation's exact facts.
    reader = captured[0]
    counts = [host.native_reads.count(url) for url in (source_url, object_url)]
    reader.read_source(source_url.removeprefix(host.src).split("/")[0], "AGENTS.md")
    reader.read_object(object_path)
    assert [host.native_reads.count(url) for url in (source_url, object_url)] == [
        count + 1 for count in counts
    ]
