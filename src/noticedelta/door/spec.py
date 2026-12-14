"""앱 정의의 llm 칸 (docs/superpowers/specs/2026-12-11-phase0-llm-door-design.md 4.2).

    "llm": {"record": "meta", "models": {"maru:default": {"use": ["pickle/pickle-general"]}},
            "upstreams": {"elice": {"base_url": "https://...", "models": {"gpt-5.6-luna": {...}}}},
            "budget": {...}, "mask": {...}}

이 모듈은 appspec을 import하지 않는다(appspec이 이것을 import한다). 뜻 검사는 (경로, 문제, 고치는 법)
튜플로 내고, appspec·에이전트 앱이 각자의 문제 모양으로 감싼다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from noticedelta.web.brand import PLATFORM_LATIN

PICKLE = "pickle"  # 마루가 기본으로 갖는 업스트림(부산대 피클). 무료 모델만
PICKLE_FREE = "pickle-general"
ALIAS_PREFIX = PLATFORM_LATIN.lower() + ":"  # 별칭은 이것으로 시작한다(maru:default)
DEFAULT_ALIAS = ALIAS_PREFIX + "default"
HEADER = f"X-{PLATFORM_LATIN}-"  # 요청·응답 머리 이름 앞(X-Maru-Session 등)
PATTERN_KINDS = ("RRN", "BIZNO", "PHONE", "EMAIL")
_KEY_NAME = r"^[a-z0-9][a-z0-9-]{0,62}$"
_UPSTREAM_NAME = r"^[a-z0-9][a-z0-9-]{0,31}$"
_PARAM = re.compile(r"^[a-z_]{1,40}$")
MAX_UPSTREAMS = 10
MAX_MODELS = 20  # 업스트림 하나에
MAX_ALIASES = 20


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Price(_Strict):
    """100만 토큰당 원. cached_input이 없으면 캐시 입력도 input 값으로 센다."""

    input: float = Field(ge=0)
    cached_input: float | None = Field(default=None, ge=0)
    output: float = Field(ge=0)


class UpstreamModel(_Strict):
    key: str | None = Field(default=None, pattern=_KEY_NAME)  # 앱 비밀값의 이름. 값은 정의에 없다
    price_krw_per_m: Price | None = None
    drop_params: list[str] = []  # 이 모델이 받지 않는 파라미터(예: GPT-5.6 계열의 temperature)
    timeout_s: float = Field(default=120, ge=1, le=300)


class Upstream(_Strict):
    base_url: str = Field(min_length=1, max_length=300)
    models: dict[str, UpstreamModel] = Field(min_length=1)


class Alias(_Strict):
    use: list[str] = Field(min_length=1, max_length=3)  # 앞이 먼저, 뒤는 대체


class DoorBudget(_Strict):
    daily_krw: float | None = Field(default=None, ge=0)
    monthly_krw: float | None = Field(default=None, ge=0)
    max_calls_per_session: int | None = Field(default=None, ge=1, le=10_000)
    optional_steps: list[str] = []  # 예산이 빠듯하면 먼저 막는 단계(X-Maru-Step)


class MaskSpec(_Strict):
    names: bool = True  # 이름 명단(앱·X-Maru-Names)이 있으면 받침 맞춘 가명으로 바꾼다
    patterns: list[Literal["RRN", "BIZNO", "PHONE", "EMAIL"]] = list(PATTERN_KINDS)


class OtlpExport(_Strict):
    """OTLP/HTTP(JSON)로 보낼 곳. endpoint는 받는 쪽의 traces 주소 그대로(예: https://수집기/v1/traces)."""

    endpoint: str = Field(min_length=1, max_length=300)
    headers_key: str | None = Field(
        default=None, pattern=_KEY_NAME
    )  # 머리 비밀값 이름("이름=값,이름=값")
    bodies: bool = False  # 본문도 싣는다(기록 수준이 masked·full일 때만)


class Export(_Strict):
    otlp: OtlpExport | None = None


class LLMSpec(_Strict):
    record: Literal["meta", "masked", "full"] = "meta"
    retention_days: int = Field(default=30, ge=1, le=365)
    models: dict[str, Alias] = {}
    upstreams: dict[str, Upstream] = {}
    budget: DoorBudget = DoorBudget()
    mask: MaskSpec = MaskSpec()
    export: Export | None = None  # OpenTelemetry 내보내기(설계 9장)


DEFAULT = LLMSpec()


class UnknownModel(ValueError):
    """별칭도, 등록한 업스트림의 모델도 아니다(또는 맨 이름이 둘 이상에 맞는다)."""


@dataclass(frozen=True)
class Target:
    upstream: str
    model: str

    def __str__(self) -> str:
        return f"{self.upstream}/{self.model}"


def aliases(llm: LLMSpec) -> dict[str, list[str]]:
    """별칭 → 대상 이름 목록. maru:default가 없으면 피클 무료 모델로 둔다."""
    out = {name: list(a.use) for name, a in llm.models.items()}
    out.setdefault(DEFAULT_ALIAS, [f"{PICKLE}/{PICKLE_FREE}"])
    return out


def registered(llm: LLMSpec) -> list[Target]:
    """부를 수 있는 업스트림 모델(개발자 등록 + 피클 무료)."""
    out = [Target(u, m) for u, up in llm.upstreams.items() for m in up.models]
    return [*out, Target(PICKLE, PICKLE_FREE)]


def _target(llm: LLMSpec, name: str) -> Target | None:
    upstream, sep, model = name.partition("/")
    if not sep:
        return None
    t = Target(upstream, model)
    return t if t in registered(llm) else None


def targets(llm: LLMSpec, model: str) -> list[Target]:
    """요청의 model → 보낼 대상(앞이 먼저). 못 찾으면 UnknownModel."""
    table = aliases(llm)
    if model in table:
        out = [_target(llm, n) for n in table[model]]
        if any(t is None for t in out):
            raise UnknownModel(f"별칭 {model}의 대상이 등록되지 않았다")
        return [t for t in out if t is not None]
    if "/" in model:
        t = _target(llm, model)
        if t is None:
            raise UnknownModel(f"등록하지 않은 모델이다: {model}")
        return [t]
    found = [t for t in registered(llm) if t.model == model]
    if len(found) != 1:
        why = (
            "둘 이상의 업스트림에 있다. 업스트림/모델로 적는다"
            if found
            else "등록하지 않은 모델이다"
        )
        raise UnknownModel(f"{model}: {why}")
    return found


def llm_problems(llm: LLMSpec, sensitivity: str) -> list[tuple[str, str, str]]:
    """뜻 검사. (경로, 문제, 고치는 법)."""
    p: list[tuple[str, str, str]] = []
    if sensitivity == "sensitive":
        p.append(("llm", "민감 앱은 서버의 LLM 문을 쓰지 않는다",
                  "기관 안의 러너 쪽 문(다음 단계)을 기다리거나 llm 칸을 지운다"))  # fmt: skip
    if llm.record == "full" and sensitivity != "public":
        p.append(("llm.record", "원문 그대로 기록은 공개 앱만 쓴다", "masked나 meta로 바꾼다"))
    if len(llm.upstreams) > MAX_UPSTREAMS:
        p.append(
            ("llm.upstreams", f"업스트림이 {len(llm.upstreams)}개다", f"{MAX_UPSTREAMS}개까지")
        )
    if len(llm.models) > MAX_ALIASES:
        p.append(("llm.models", f"별칭이 {len(llm.models)}개다", f"{MAX_ALIASES}개까지"))
    for name, up in llm.upstreams.items():
        at = f"llm.upstreams.{name}"
        if name == PICKLE:
            p.append((at, f"{PICKLE}는 플랫폼이 쓰는 이름이다", "다른 이름을 고른다"))
            continue
        if not re.match(_UPSTREAM_NAME, name):
            p.append((at, "업스트림 이름은 영문 소문자·숫자·-로 32자까지", "예: elice"))
        if not up.base_url.startswith("https://"):
            p.append((f"{at}.base_url", "https 주소만 받는다", "https://로 시작하는 주소를 적는다"))
        if len(up.models) > MAX_MODELS:
            p.append((f"{at}.models", f"모델이 {len(up.models)}개다", f"{MAX_MODELS}개까지"))
        for m, spec in up.models.items():
            if "/" in m or not m.strip():
                p.append(
                    (f"{at}.models.{m}", "모델 이름에 /를 쓰지 않는다", "공급자가 쓰는 이름 그대로")
                )
            for param in spec.drop_params:
                if not _PARAM.match(param) or param in ("model", "messages", "input"):
                    p.append((f"{at}.models.{m}.drop_params", f"뺄 수 없는 파라미터: {param}",
                              "temperature 같은 선택 파라미터만"))  # fmt: skip
    otlp = llm.export.otlp if llm.export else None
    if otlp is not None and not otlp.endpoint.startswith("https://"):
        p.append(
            (
                "llm.export.otlp.endpoint",
                "https 주소만 받는다",
                "https://로 시작하는 traces 주소를 적는다",
            )
        )
    for alias, a in llm.models.items():
        if not alias.startswith(ALIAS_PREFIX) or len(alias) > 60:
            p.append(
                (
                    f"llm.models.{alias}",
                    f"별칭은 {ALIAS_PREFIX}로 시작한다",
                    f"예: {ALIAS_PREFIX}review",
                )
            )
        for i, name in enumerate(a.use):
            if _target(llm, name) is None:
                p.append((f"llm.models.{alias}.use.{i}", f"등록하지 않은 대상: {name}",
                          f"업스트림/모델로 적는다(무료 기본은 {PICKLE}/{PICKLE_FREE})"))  # fmt: skip
    for i, step in enumerate(llm.budget.optional_steps):
        if not 0 < len(step) <= 64:
            p.append(
                (
                    f"llm.budget.optional_steps.{i}",
                    "단계 이름은 1~64자",
                    f"{HEADER}Step에 쓰는 이름",
                )
            )
    return p
