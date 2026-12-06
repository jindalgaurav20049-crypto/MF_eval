import pytest
from pydantic import TypeAdapter, ValidationError

from app.models.contracts import (
    DEFAULT_PRESENTATION_PROFILE,
    ERROR_HTTP_STATUS,
    INITIAL_PRESENTATION_BY_KNOWLEDGE,
    AmountBand,
    ErrorBody,
    ErrorCode,
    ErrorResponse,
    Goal,
    Horizon,
    InvestmentStyle,
    Knowledge,
    Period,
    PresentationProfile,
    Priority,
    SchemeId,
    UserContext,
)
from app.models.schemas import AnalysisMode

scheme_id = TypeAdapter(SchemeId)


def _context(**overrides):
    data = dict(
        goal=Goal.WEALTH_GROWTH,
        horizon=Horizon.TEN_PLUS_Y,
        investment_style=InvestmentStyle.MONTHLY_SIP,
        amount_band=AmountBand.TEN_TO_25K,
        knowledge=Knowledge.NEW,
        priorities=[Priority.GROWTH, Priority.LOWER_VOLATILITY],
    )
    data.update(overrides)
    return UserContext(**data)


def test_scheme_id_accepts_amfi_codes():
    assert scheme_id.validate_python("118778") == "118778"
    assert scheme_id.validate_python("101206") == "101206"


@pytest.mark.parametrize("bad", ["", "abc", "12", "INF179K01WM1", "118778 ", "-118778", "1187.78"])
def test_scheme_id_rejects_non_codes(bad):
    with pytest.raises(ValidationError):
        scheme_id.validate_python(bad)


def test_user_context_valid():
    ctx = _context()
    assert ctx.schema_version == 1
    assert ctx.goal is Goal.WEALTH_GROWTH


def test_user_context_amount_band_optional():
    assert _context(amount_band=None).amount_band is None


def test_user_context_priorities_max_three():
    with pytest.raises(ValidationError):
        _context(
            priorities=[
                Priority.GROWTH,
                Priority.LOW_COST,
                Priority.INCOME,
                Priority.TAX_EFFICIENCY,
            ]
        )


def test_user_context_priorities_no_duplicates():
    with pytest.raises(ValidationError):
        _context(priorities=[Priority.GROWTH, Priority.GROWTH])


def test_user_context_rejects_unknown_goal():
    with pytest.raises(ValidationError):
        UserContext(
            goal="get_rich_quick",
            horizon=Horizon.TEN_PLUS_Y,
            investment_style=InvestmentStyle.MONTHLY_SIP,
            knowledge=Knowledge.NEW,
        )


def test_default_presentation_profile_is_beginner():
    p = DEFAULT_PRESENTATION_PROFILE
    assert p.mode is AnalysisMode.BEGINNER
    assert p.show_advanced_toggle is True
    assert [m.value for m in p.priority_metrics] == [
        "goal_fit",
        "downside",
        "long_term_return",
        "consistency",
        "cost",
    ]


def test_presentation_profile_json_shape():
    data = PresentationProfile().model_dump(mode="json")
    assert set(data) == {
        "mode",
        "priority_metrics",
        "explanation_depth",
        "default_chart",
        "show_advanced_toggle",
    }


def test_every_knowledge_level_has_an_initial_presentation():
    assert set(INITIAL_PRESENTATION_BY_KNOWLEDGE) == set(Knowledge)


def test_every_error_code_has_an_http_status():
    assert set(ERROR_HTTP_STATUS) == set(ErrorCode)


def test_error_response_shape():
    body = ErrorResponse(
        error=ErrorBody(code=ErrorCode.SCHEME_NOT_FOUND, message="We could not find that fund.")
    ).model_dump(mode="json")
    assert body == {
        "error": {
            "code": "scheme_not_found",
            "message": "We could not find that fund.",
            "details": None,
        }
    }


def test_periods_match_existing_api_labels():
    assert [p.value for p in Period] == ["1M", "3M", "6M", "1Y", "3Y", "5Y", "ALL"]
