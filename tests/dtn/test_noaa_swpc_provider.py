from app.services.dtn.noaa_swpc_provider import NoaaSwpcProvider


def test_noaa_scales_parser_reads_observed_radio_blackout_only():
    payload = {
        "0": {
            "DateStamp": "2026-12-05",
            "TimeStamp": "06:00:00",
            "R": {"Scale": "2", "Text": "moderate"},
        },
        "1": {
            "DateStamp": "2026-12-05",
            "TimeStamp": "06:00:00",
            "R": {"Scale": None, "Text": None, "MinorProb": "40"},
        },
    }
    events = NoaaSwpcProvider._parse_scales(payload)
    assert len(events) == 1
    assert events[0]["severity"] == "R2"
    assert events[0]["scope"] == "HF_SUNLIT_SIDE"


def test_noaa_scales_parser_does_not_treat_forecast_probability_as_current_blackout():
    payload = {
        "0": {"R": {"Scale": "0", "Text": "none"}},
        "1": {"R": {"Scale": None, "MinorProb": "80"}},
    }
    assert NoaaSwpcProvider._parse_scales(payload) == []
