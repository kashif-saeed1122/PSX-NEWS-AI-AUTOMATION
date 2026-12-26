import time
from agents import claude_client as cc

KEPT = {"shariah_analyst", "nccpl_ocr", "sector_narrative", "news_tagging"}


def test_stage_map_has_only_kept_stages():
    assert set(cc.STAGE_DEFAULTS) == KEPT


def test_stale_overrides_for_removed_stages_are_ignored():
    cc._stage_cache.update(ts=time.time(), val={"triage": {"model": cc.SONNET},
                                                "shariah_analyst": {"model": cc.SONNET}})
    try:
        cfgs = cc.all_stage_configs()
        assert set(cfgs) == KEPT and cfgs["shariah_analyst"]["model"] == cc.SONNET
    finally:
        cc.clear_stage_cache()
