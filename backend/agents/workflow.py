"""LangGraph-based, session-scoped agent orchestration."""
from __future__ import annotations

import logging
import os
import random
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, TypedDict

try:
    from langgraph.graph import END, START, StateGraph
except ImportError:  # The deterministic demo remains usable without optional AI packages.
    END = START = StateGraph = None


class AgentState(TypedDict, total=False):
    message: str
    history: list[dict[str, str]]
    language: str
    intent: str
    selected_agent: str
    activity: list[str]
    response: str
    pending_action: dict[str, Any] | None
    provider: str
    provider_notice: str


class AIProviderError(Exception):
    """Safe marker for provider failures; never contains provider credentials."""

    code = "ai_provider_unavailable"


logger = logging.getLogger(__name__)
OPENAI_RATE_LIMIT_RETRIES = 2
OPENAI_RETRY_DELAY_CAP_SECONDS = 2.0


INTENT_RULES = [
    ("medicine", ("remind", "medication reminder", "medicine reminder", "take my medicine", "mandu gurthu", "mandu teesukovali", "gurtu cheyyi")),
    ("appointment", ("appointment", "book a doctor", "see a doctor", "reschedule", "doctor ni kalavali", "appointment book")),
    ("report", ("report", "lab result", "blood test", "upload pdf")),
    ("tracking", ("track", "log my", "blood pressure", "heart rate", "water intake", "sleep", "record cheyyi", "bp track")),
]


def identify_intent(message: str) -> str:
    text = message.lower()
    for intent, phrases in INTENT_RULES:
        if any(phrase in text for phrase in phrases):
            return intent
    localized_phrases = {
        "medicine": ("మందు గుర్తు", "ఔషధం గుర్తు", "మందు తీసుకోవాలి"),
        "appointment": ("డాక్టర్ అపాయింట్‌మెంట్", "డాక్టర్‌ను కలవాలి", "అపాయింట్‌మెంట్ బుక్"),
        "report": ("వైద్య నివేదిక", "రిపోర్ట్", "పరీక్ష ఫలితాలు"),
        "tracking": ("ఆరోగ్యాన్ని నమోదు", "గుండె స్పందన", "రక్తపోటు", "నీటి పరిమాణం"),
    }
    for intent, phrases in localized_phrases.items():
        if any(phrase in text for phrase in phrases):
            return intent
    return "health_information"


def _rate_limit_details(error: Exception) -> tuple[str, float | None, str, str] | None:
    try:
        from openai import RateLimitError
    except ImportError:
        return None
    current: BaseException | None = error
    visited: set[int] = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        if isinstance(current, RateLimitError):
            body = current.body
            error_body = body.get("error", body) if isinstance(body, dict) else {}
            raw_code = error_body.get("code", "") if isinstance(error_body, dict) else ""
            raw_type = error_body.get("type", "") if isinstance(error_body, dict) else ""
            code = _safe_provider_error_identifier(raw_code)
            error_type = _safe_provider_error_identifier(raw_type)
            if code in {
                "insufficient_quota",
                "billing_hard_limit_reached",
                "credit_balance_exhausted",
            } or error_type in {
                "insufficient_quota",
                "billing_hard_limit_reached",
            }:
                category = "quota"
            elif code in {"rate_limit_exceeded", "requests", "tokens"} or error_type == "rate_limit_error":
                category = "request_limit"
            else:
                category = "unknown"

            headers = current.response.headers
            retry_after = headers.get("retry-after")
            delay = None
            if retry_after:
                try:
                    delay = max(0.0, float(retry_after))
                except ValueError:
                    try:
                        retry_at = parsedate_to_datetime(retry_after)
                        if retry_at.tzinfo is None:
                            retry_at = retry_at.replace(tzinfo=timezone.utc)
                        delay = max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
                    except (TypeError, ValueError, OverflowError):
                        delay = None
            return category, delay, code, error_type
        current = current.__cause__ or current.__context__
    return None


def _safe_provider_error_identifier(value: Any) -> str:
    if isinstance(value, str) and re.fullmatch(r"[a-z0-9_]{1,64}", value.lower()):
        return value.lower()
    return "unknown"


def _demo_fallback_notice(
    language: str,
    category: str,
    retries: int,
    retry_deferred: bool,
    error_code: str,
) -> str:
    if category == "quota":
        if error_code == "credit_balance_exhausted":
            return _localized(
                language,
                "OpenAI returned credit_balance_exhausted: the configured project has no available API credits. This is an account quota or billing issue, not a temporary request rate limit. Check the project’s billing and add credits if needed. This reply uses deterministic demo content, not an LLM response.",
                "OpenAI credit_balance_exhausted అని తెలిపింది: అమర్చిన ప్రాజెక్ట్‌లో API క్రెడిట్‌లు అందుబాటులో లేవు. ఇది ఖాతా కోటా లేదా బిల్లింగ్ సమస్య; తాత్కాలిక అభ్యర్థన పరిమితి కాదు. ప్రాజెక్ట్ బిల్లింగ్‌ను తనిఖీ చేసి అవసరమైతే క్రెడిట్‌లు జోడించండి. ఈ సమాధానం నిర్ణీత డెమో సమాచారం మాత్రమే; LLM సమాధానం కాదు.",
                "OpenAI credit_balance_exhausted ani cheppindi: configured project lo API credits levu. Idi account quota/billing issue, temporary request rate limit kaadu. Project billing check chesi avasaram aithe credits add cheyyandi. Ee reply deterministic demo content, LLM response kaadu.",
            )
        code_note = f" (code: {error_code})" if error_code != "unknown" else ""
        return _localized(
            language,
            f"OpenAI reports an account quota or billing limit{code_note}. This is not a temporary request rate limit. This reply uses deterministic demo content, not an LLM response. Check the OpenAI project’s usage and billing settings.",
            f"OpenAI ఖాతా కోటా లేదా బిల్లింగ్ పరిమితిని నివేదించింది{f' (కోడ్: {error_code})' if error_code != 'unknown' else ''}. ఇది తాత్కాలిక అభ్యర్థన పరిమితి కాదు. ఈ సమాధానం నిర్ణీత డెమో సమాచారం మాత్రమే; LLM సమాధానం కాదు. OpenAI ప్రాజెక్ట్ వినియోగం, బిల్లింగ్ సెట్టింగ్‌లను తనిఖీ చేయండి.",
            f"OpenAI account quota leda billing limit undani report chesindi{code_note}. Idi temporary request rate limit kaadu. Ee reply deterministic demo content, LLM response kaadu. OpenAI project usage, billing settings check cheyyandi.",
        )
    if category == "request_limit" and retry_deferred:
        code_note = f" (code: {error_code})" if error_code != "unknown" else ""
        return _localized(
            language,
            f"OpenAI asked us to wait longer than MediMind’s safe retry limit{code_note}. This is a temporary request rate limit. This reply uses deterministic demo content, not an LLM response. Try again later.",
            f"MediMind సురక్షిత రీట్రై పరిమితికంటే ఎక్కువసేపు వేచి ఉండమని OpenAI కోరింది{f' (కోడ్: {error_code})' if error_code != 'unknown' else ''}. ఇది తాత్కాలిక అభ్యర్థన పరిమితి. ఈ సమాధానం నిర్ణీత డెమో సమాచారం మాత్రమే; LLM సమాధానం కాదు. తర్వాత మళ్లీ ప్రయత్నించండి.",
            f"MediMind safe retry limit kanna ekkuva sepu wait cheyyamani OpenAI adigindi{code_note}. Idi temporary request rate limit. Ee reply deterministic demo content, LLM response kaadu. Konchem sepu tarvata try cheyyandi.",
        )
    if category == "request_limit":
        code_note = f" (code: {error_code})" if error_code != "unknown" else ""
        return _localized(
            language,
            f"OpenAI’s request rate limit{code_note} persisted after {retries} brief, bounded retries. This is separate from account quota or billing. This reply uses deterministic demo content, not an LLM response. Try again later.",
            f"{retries} పరిమిత రీట్రై ప్రయత్నాల తర్వాత కూడా OpenAI అభ్యర్థన పరిమితి{f' (కోడ్: {error_code})' if error_code != 'unknown' else ''} కొనసాగింది. ఇది ఖాతా కోటా లేదా బిల్లింగ్ సమస్యకు భిన్నమైనది. ఈ సమాధానం నిర్ణీత డెమో సమాచారం మాత్రమే; LLM సమాధానం కాదు. తర్వాత మళ్లీ ప్రయత్నించండి.",
            f"{retries} bounded retry attempts tarvata kuda OpenAI request rate limit{code_note} undi. Idi account quota/billing issue ki different. Ee reply deterministic demo content, LLM response kaadu. Tarvata malli try cheyyandi.",
        )
    code_note = f" (code: {error_code})" if error_code != "unknown" else ""
    return _localized(
        language,
        f"OpenAI returned an unclassified rate-limit response{code_note}; it is unclear whether this is a temporary request limit or an account quota. This reply uses deterministic demo content, not an LLM response. Try again later or check your OpenAI project usage.",
        f"OpenAI వర్గీకరించలేని పరిమితి సమాధానం ఇచ్చింది{f' (కోడ్: {error_code})' if error_code != 'unknown' else ''}; ఇది తాత్కాలిక అభ్యర్థన పరిమితా లేదా ఖాతా కోటానా అనేది స్పష్టం కాలేదు. ఈ సమాధానం నిర్ణీత డెమో సమాచారం మాత్రమే; LLM సమాధానం కాదు. తర్వాత మళ్లీ ప్రయత్నించండి లేదా OpenAI ప్రాజెక్ట్ వినియోగాన్ని తనిఖీ చేయండి.",
        f"OpenAI classify cheyyani rate limit response ichindi{code_note}; idi temporary request limit aa account quota aa ani clear kaadu. Ee reply deterministic demo content, LLM response kaadu. Tarvata try cheyyandi leda OpenAI project usage check cheyyandi.",
    )


def _demo_health_information(message: str, language: str = "en") -> str:
    if re.search(r"\bfever\b|జ్వరం|\b(?:jvaram|jwaram)\b", message, re.I):
        if language == "te":
            return (
                "జ్వరం అంటే శరీర ఉష్ణోగ్రత తాత్కాలికంగా పెరగడం. పెద్దవారిలో 38°C (100.4°F) లేదా అంతకంటే ఎక్కువ "
                "ఉష్ణోగ్రతను సాధారణంగా జ్వరంగా పరిగణిస్తారు; అయితే వయస్సు, ఉష్ణోగ్రత కొలిచిన విధానం కూడా ముఖ్యం. "
                "జ్వరానికి అనేక కారణాలు ఉండవచ్చు; జ్వరం ఒక్కటే ఏ వ్యాధినీ నిర్ధారించదు. 3 నెలల లోపు శిశువుకు "
                "38°C (100.4°F) లేదా అంతకంటే ఎక్కువ ఉష్ణోగ్రత ఉంటే వెంటనే ఆరోగ్య నిపుణుడిని సంప్రదించండి. "
                "శ్వాస తీసుకోవడంలో ఇబ్బంది, కొత్తగా గందరగోళం, మూర్ఛ, తీవ్రమైన తలనొప్పి లేదా మెడ బిగుసుకుపోవడం, "
                "మేల్కొలపడం కష్టమైతే తక్షణ వైద్య సహాయం పొందండి. ఇది సాధారణ విద్యా సమాచారం మాత్రమే; వైద్య నిర్ధారణ కాదు."
            )
        if language == "tl":
            return (
                "Jvaram ante body temperature temporary ga peragadam. Adults lo 38°C (100.4°F) leda ekkuva "
                "temperature ni fever ga consider chestaru; age mariyu temperature ela measure chesaro kuda mukhyam. "
                "Fever okkate oka disease ni identify cheyyadu. 3 nelala kanna takkuva baby ki 38°C (100.4°F) "
                "leda ekkuva temperature unte doctor ni ventane contact cheyyandi. Breathing problem, confusion, "
                "seizure, severe headache leda stiff neck unte urgent medical help teesukondi. Idi general "
                "education matrame; diagnosis kaadu."
            )
        return (
            "A fever is a temporary rise in body temperature. In adults, 38°C (100.4°F) or higher is often "
            "considered a fever, though age and how the temperature is measured matter. Fever can have many "
            "causes and does not identify a condition by itself. For a baby younger than 3 months with a "
            "temperature of 38°C (100.4°F) or higher, contact a healthcare professional promptly. Seek "
            "urgent help for trouble breathing, new confusion, a seizure, severe headache or stiff neck, or "
            "difficulty waking. This is general education, not a diagnosis."
        )
    if language == "te":
        return "నేను సాధారణ ఆరోగ్య విద్యా సమాచారాన్ని అందించగలను; వ్యాధిని నిర్ధారించలేను లేదా చికిత్సను సూచించలేను. మీకు కావాల్సిన ఆరోగ్య అంశం గురించి అడగండి. లక్షణాలు తీవ్రమైనవి లేదా అత్యవసరమైనవి అనిపిస్తే వెంటనే వైద్య నిపుణుల సహాయం పొందండి."
    if language == "tl":
        return "Ee specific health question ki verified demo answer naa daggara ledu, kabatti oohinchi cheppanu. General health information kosam fever lanti common topic gurinchi adagandi. Mee symptoms gurinchi concern unte healthcare professional ni contact cheyyandi; severe leda sudden symptoms unte urgent medical help teesukondi. Idi education matrame, diagnosis kaadu."
    return (
        "I don’t have a verified demo answer for this specific health question, so I won’t guess. Ask about "
        "a common topic such as fever for general educational information. For personal symptoms, contact "
        "a healthcare professional; seek urgent help for severe or sudden symptoms. This is education, "
        "not a diagnosis."
    )


def _localized(language: str, english: str, telugu: str, tanglish: str | None = None) -> str:
    if language == "te":
        return telugu
    if language == "tl" and tanglish:
        return tanglish
    return english


def _input_agent(state: AgentState) -> AgentState:
    return {"activity": ["User Input Agent · Request received and normalized"]}


def _orchestrator_agent(state: AgentState) -> AgentState:
    intent = identify_intent(state.get("message", ""))
    names = {
        "medicine": "Medicine Reminder Agent",
        "appointment": "Appointment Assistant Agent",
        "report": "Medical Report Analyzer Agent",
        "tracking": "Personal Health Tracking Agent",
        "health_information": "Health Information Agent",
    }
    return {
        "intent": intent,
        "selected_agent": names[intent],
        "activity": state.get("activity", []) + [
            "Main Orchestrator Agent · Intent identified: " + intent.replace("_", " "),
            "Main Orchestrator Agent · Routed task to " + names[intent],
        ],
    }


def _specialist_agent(state: AgentState) -> AgentState:
    intent = state.get("intent", "health_information")
    text = state.get("message", "")
    language = state.get("language", "en")
    response = ""
    pending = None
    provider = "demo"
    provider_notice = ""
    if intent == "medicine":
        time_match = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text, re.I)
        name_match = re.search(r"(?:take|taking)\s+(?:my\s+)?(?:prescribed\s+)?(.+?)(?:\s+every|\s+at\s+|\s+daily|$)", text, re.I)
        medicine = (name_match.group(1).strip(" .") if name_match else "").replace("prescribed ", "")
        reminder_time = None
        if time_match:
            hour = int(time_match.group(1)) % 12
            if time_match.group(3).lower() == "pm":
                hour += 12
            reminder_time = f"{hour:02d}:{time_match.group(2) or '00'}"
        if medicine and reminder_time:
            pending = {"type": "create_reminder", "data": {
                "name": medicine, "dosage": "", "time": reminder_time,
                "frequency": "Daily", "start_date": "", "end_date": "",
            }}
            if language == "te":
                response = f"అర్థమైంది: మీరు {medicine} మందును ప్రతిరోజూ {time_match.group(1)}:{time_match.group(2) or '00'} {time_match.group(3).upper()} గంటలకు తీసుకోవాలని గుర్తు చేస్తాను. ఈ రిమైండర్‌ను సేవ్ చేసే ముందు దయచేసి నిర్ధారించండి."
            elif language == "tl":
                response = f"Sare, mee prescribed medicine {medicine} ni daily {time_match.group(1)}:{time_match.group(2) or '00'} {time_match.group(3).upper()} ki gurthu chestanu. Save cheyyadaniki mundu confirm cheyyandi."
            else:
                response = f"I understood: remind you to take {medicine} daily at {time_match.group(1)}:{time_match.group(2) or '00'} {time_match.group(3).upper()}. Please confirm before I save this reminder."
        else:
            response = _localized(
                language,
                "I can prepare a reminder for a prescribed medicine. Please include its name and time (for example: “Remind me to take my prescribed medicine every day at 8 AM”). I will not suggest medicines or change prescribed doses.",
                "వైద్యుడు సూచించిన మందుకు రిమైండర్ సిద్ధం చేయగలను. మందు పేరు, సమయాన్ని చెప్పండి (ఉదాహరణ: “వైద్యుడు సూచించిన మందును ప్రతిరోజూ ఉదయం 8 గంటలకు గుర్తు చేయండి”). నేను మందులను సూచించను లేదా సూచించిన మోతాదును మార్చను.",
                "Prescribed medicine ki reminder set cheyyagalanu. Medicine peru mariyu time cheppandi (example: daily 8 AM). Nenu medicine suggest cheyyanu leda dose change cheyyanu.",
            )
    elif intent == "appointment":
        response = _localized(
            language,
            "I can help prepare an appointment request using our clearly labeled demo doctors. Choose a doctor, date, and time in Doctor Appointments; I’ll ask for your confirmation before saving. This is not a real hospital booking.",
            "స్పష్టంగా గుర్తించిన డెమో వైద్యులతో అపాయింట్‌మెంట్ అభ్యర్థనను సిద్ధం చేయగలను. డాక్టర్ అపాయింట్‌మెంట్‌లలో వైద్యుడు, తేదీ, సమయాన్ని ఎంచుకోండి; సేవ్ చేసే ముందు మీ నిర్ధారణ అడుగుతాను. ఇది నిజమైన ఆసుపత్రి బుకింగ్ కాదు.",
            "Demo doctors tho appointment request prepare cheyyagalanu. Doctor, date, time select cheyyandi; save chese mundu mee confirmation adugutanu. Idi real hospital booking kaadu.",
        )
    elif intent == "report":
        response = _localized(
            language,
            "Upload a PDF in Medical Reports and I’ll extract its readable text for a plain-language summary. I only compare values when the report itself includes reference ranges; this is not a diagnosis.",
            "వైద్య నివేదికల్లో PDF అప్‌లోడ్ చేయండి; చదవగలిగే పాఠ్యాన్ని తీసి సరళమైన సారాంశం ఇస్తాను. నివేదికలో సూచన పరిధులు ఉన్నప్పుడు మాత్రమే విలువలను పోలుస్తాను; ఇది వైద్య నిర్ధారణ కాదు.",
            "Medical Reports lo PDF upload cheyyandi; readable text extract chesi simple summary istanu. Report lo reference ranges unte matrame values compare chestanu. Idi diagnosis kaadu.",
        )
    elif intent == "tracking":
        response = _localized(
            language,
            "You can record temperature, blood pressure, heart rate, sleep, water, and weight in Health Tracker. I’ll display your entries as trends without drawing unsupported medical conclusions.",
            "ఆరోగ్య ట్రాకర్‌లో ఉష్ణోగ్రత, రక్తపోటు, హృదయ స్పందన, నిద్ర, నీరు, బరువును నమోదు చేయవచ్చు. ఆధారంలేని వైద్య నిర్ధారణలు చేయకుండా మీ నమోదులను మార్పులుగా చూపిస్తాను.",
            "Health Tracker lo temperature, BP, heart rate, sleep, water, weight record cheyyachu. Unsupported medical conclusions lekunda trends chupistanu.",
        )
    else:
        response = _demo_health_information(text, language)
        configured_provider = os.getenv("AI_PROVIDER", "demo").strip().lower()
        if configured_provider == "openai" and not os.getenv("OPENAI_API_KEY"):
            provider_notice = _localized(
                language,
                "OpenAI is not configured; this reply uses deterministic demo content, not an LLM response.",
                "OpenAI అమర్చబడలేదు; ఈ సమాధానం నిర్ణీత డెమో సమాచారం, LLM సమాధానం కాదు.",
                "OpenAI configure cheyyaledu; ee reply deterministic demo content, LLM response kaadu.",
            )
        elif configured_provider not in ("demo", "openai"):
            raise AIProviderError("Unsupported AI provider configuration.")
        elif configured_provider == "openai":
            try:
                from langchain_openai import ChatOpenAI
                history = state.get("history", [])[-8:]
                if language == "te":
                    safety_rules = "మీరు MediMind AI అనే ఆరోగ్య విద్యా సహాయకుడు. సంక్షిప్తమైన సాధారణ సమాచారాన్ని మాత్రమే తెలుగులో ఇవ్వండి. వ్యాధి నిర్ధారణ చేయవద్దు, మందులు సూచించవద్దు, మందుల మోతాదును మార్చవద్దు. అనిశ్చితిని స్పష్టంగా చెప్పండి. అత్యవసర పరిస్థితుల్లో తక్షణ వైద్య సహాయం పొందమని సూచించండి. మీరు వైద్య నిపుణులమని చెప్పవద్దు."
                elif language == "tl":
                    safety_rules = "You are MediMind AI, an educational healthcare assistant. Reply in natural Tanglish: romanized Telugu mixed with English, using Latin script. Give general information only. Never diagnose, prescribe, or change medicine doses. State uncertainty and recommend urgent professional help for emergencies. Do not claim to be a clinician."
                else:
                    safety_rules = "You are MediMind AI, an educational healthcare assistant. Give concise general information only. Never diagnose, prescribe, or change medication. State uncertainty. For possible emergencies, recommend immediate professional help. Do not claim to be a clinician."
                messages = [("system", safety_rules)]
                messages.extend((item.get("role", "user"), item.get("content", "")) for item in history)
                messages.append(("user", text))
                chat = ChatOpenAI(
                    model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                    temperature=0.2,
                    max_retries=0,
                )
                for retry_number in range(OPENAI_RATE_LIMIT_RETRIES + 1):
                    try:
                        response = str(chat.invoke(messages).content)
                        break
                    except Exception as exc:
                        details = _rate_limit_details(exc)
                        if details is None:
                            raise AIProviderError("The configured AI provider is unavailable.") from None
                        category, retry_after, error_code, error_type = details
                        can_retry = category == "request_limit" and retry_number < OPENAI_RATE_LIMIT_RETRIES
                        retry_deferred = retry_after is not None and retry_after > OPENAI_RETRY_DELAY_CAP_SECONDS
                        if can_retry and not retry_deferred:
                            base_delay = 0.5 * (2 ** retry_number)
                            delay = random.uniform(base_delay / 2, base_delay)
                            if retry_after is not None:
                                delay = max(delay, retry_after)
                            logger.warning(
                                "OpenAI returned HTTP 429 "
                                "(category=%s; code=%s; type=%s); retry %d/%d after %.2f seconds.",
                                category,
                                error_code,
                                error_type,
                                retry_number + 1,
                                OPENAI_RATE_LIMIT_RETRIES,
                                delay,
                            )
                            time.sleep(delay)
                            continue

                        retries_used = retry_number
                        logger.warning(
                            "OpenAI rate limit ended in deterministic fallback "
                            "(category=%s; code=%s; type=%s; retries=%d; retry_deferred=%s).",
                            category,
                            error_code,
                            error_type,
                            retries_used,
                            retry_deferred,
                        )
                        response = _demo_health_information(text, language)
                        provider = "demo_fallback"
                        provider_notice = _demo_fallback_notice(
                            language,
                            category,
                            retries_used,
                            retry_deferred,
                            error_code,
                        )
                        break
            except Exception as exc:
                if isinstance(exc, AIProviderError):
                    raise
                raise AIProviderError("The configured AI provider is unavailable.") from None
            else:
                if provider != "demo_fallback":
                    provider = "openai"
    return {
        "response": response,
        "pending_action": pending,
        "provider": provider,
        "provider_notice": provider_notice,
        "activity": state.get("activity", []) + [state.get("selected_agent", "Specialist Agent") + " · Task processed"],
    }


def _response_agent(state: AgentState) -> AgentState:
    return {"activity": state.get("activity", []) + ["Response Agent · Safety-reviewed reply prepared"]}


def _build_graph():
    if StateGraph is None:
        return None
    graph = StateGraph(AgentState)
    graph.add_node("user_input", _input_agent)
    graph.add_node("orchestrator", _orchestrator_agent)
    graph.add_node("specialist", _specialist_agent)
    graph.add_node("response", _response_agent)
    graph.add_edge(START, "user_input")
    graph.add_edge("user_input", "orchestrator")
    graph.add_edge("orchestrator", "specialist")
    graph.add_edge("specialist", "response")
    graph.add_edge("response", END)
    return graph.compile()


_GRAPH = _build_graph()


def run_workflow(message: str, history: list[dict[str, str]] | None = None, language: str = "en") -> AgentState:
    """Run the graph; keep request context isolated to this invocation."""
    initial: AgentState = {
        "message": message,
        "history": history or [],
        "language": "te" if language == "te" else "tl" if language in {"tl", "tanglish"} else "en",
        "activity": [],
        "provider": "demo",
    }
    if _GRAPH is not None:
        result = _GRAPH.invoke(initial)
    else:
        result = _input_agent(initial)
        result.update(_orchestrator_agent({**initial, **result}))
        result.update(_specialist_agent({**initial, **result}))
        result.update(_response_agent({**initial, **result}))
    if result.get("provider_notice"):
        result["response"] = result["response"] + "\n\n" + result["provider_notice"]
    return result
