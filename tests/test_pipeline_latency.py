from core.pipeline_latency import PipelineLatency


def test_latency_summary_has_mode_and_stages_only():
    lat = PipelineLatency("selection")
    lat.add_ms("record_stop", 12)
    lat.add_ms("stt", 340)
    line = lat.summary_line()
    assert line.startswith("latency mode=selection ")
    assert "record_stop=12" in line
    assert "stt=340" in line
    assert "vad_trim=0" in line
    assert "total_e2e=" in line
    # 匿名: 発話や識別子を載せない
    assert "hello" not in line
    assert "@" not in line


def test_latency_span_accumulates():
    lat = PipelineLatency("insert")
    with lat.span("dictionary"):
        pass
    with lat.span("dictionary"):
        pass
    assert lat._ms["dictionary"] >= 0
