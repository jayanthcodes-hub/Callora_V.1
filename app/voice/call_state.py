"""Structured live call state and Pan-Indian intent detectors (Tenglish, Hinglish, English+).

Evolved from sravani-voice-agent/server/call_state.py for outbound/inbound sales telecalling.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Literal

CallDirection = Literal["inbound", "outbound"]

# Clear termination intents across Tenglish, Telugu, Hinglish, Hindi, Tamil, Kannada, English
_TERMINATION_RE = re.compile(
    r"(?:"
    r"call\s*(?:cut|kat|end|disconnect|close)\s*(?:cheyandi|chey|cheyyandi|karo|kar\s*do)?|"
    r"phone\s*(?:petteyandi|pettu|rakho|rakh\s*do|cut(?:\s*cheyandi|\s*chey|\s*karo)?|disconnect)|"
    r"disconnect\s*(?:cheyandi|chey|karo|the call)?|"
    r"hang\s*up|end\s*(?:the\s*)?call|"
    r"avasaram?\s*(?:ledhu|ledandi|ledu)|"
    r"inka\s*(?:vaddu|vaddhandi|chaalu|emi\s*vaddu)|"
    r"abhi\s*nahi\s*(?:chahiye|baat)|rakhta\s*hoon|rakhti\s*hoon|phone\s*kaat|"
    r"^\s*(?:bye|goodbye|bye\s*andi|bye\s*ji|untaanu|untanandi|ok\s*bye|okay\s*bye|sare\s*bye|thanks\s*bye|theek\s*hai\s*bye)[.!?\s]*$|"
    r"కాల్\s*కట్\s*చేయండి|ఫోన్\s*పెట్టేయండి|అవసరం\s*లేదండి|ఇంకా\s*వద్దు|ఉంటాను|"
    r"फोन\s*रखो|कॉल\s*काट|अभी\s*नहीं\s*चाहिए"
    r")",
    re.IGNORECASE,
)

# Wait / hold-on phrases across Tenglish, Hinglish, English
_WAIT_REQUEST_RE = re.compile(
    r"(?:one\s*minute|one\s*second|hold\s*on|please\s*wait|wait\s*(?:a\s*sec|cheyandi|chey|karo)|"
    r"okka\s*(?:nimisham|second)|aagandi|ek\s*minute|ruko|rukiye|thoda\s*ruko|"
    r"ఒక్క\s*నిమిషం|ఆగండి|एक\s*मिनट|रुकिए)",
    re.IGNORECASE,
)

# Short backchannels that shouldn't skew latency metrics
_SHORT_ACK_RE = re.compile(
    r"^\s*(?:hmm+|mm+|ha+|haa+|haan+|aa+|oh+|okay|ok|sare|achha|accha|avuna|avunu|theek|ji|haan\s*ji|హా|ఆ|ఊ|ఓకే|సరే|हाँ|जी|अच्छा)[.!?, ]*$",
    re.IGNORECASE,
)

_EMOTION_CUES = {
    "frustrated": re.compile(r"irritat|frustrat|annoy|stop calling|don't call|mat call|malli call cheyoddu|spam", re.I),
    "busy": re.compile(r"\bbusy\b|driving|meeting|quick|tarvaatha|ippudu kaadhu|baad mein|abhi nahi|later", re.I),
    "hesitant_diplomatic": re.compile(
        r"chusthaanu|chepthanu|soch\s*ke|batata\s*hoon|dekh\s*lenge|whatsapp|partner|discuss|think\s*about\s*it|compare",
        re.I,
    ),
    "interested": re.compile(
        r"interested|demo|pricing|price|quote|quotation|onboard|start|book|schedule|kitna|entha|cost",
        re.I,
    ),
}


def is_termination_intent(text: str) -> bool:
    return bool(text and _TERMINATION_RE.search(text.strip()))


def is_wait_request(text: str) -> bool:
    return bool(text and _WAIT_REQUEST_RE.search(text))


def is_short_acknowledgement(text: str) -> bool:
    return bool(text and _SHORT_ACK_RE.match(text.strip()))


@dataclass
class TelecallState:
    call_id: str
    lead_id: str | None = None
    campaign_id: str | None = None
    call_direction: CallDirection = "outbound"
    call_status: str = "CONNECTING"
    detected_language: str = "Tenglish"
    live_category_hint: str | None = None
    live_sub_category: str | None = None
    dnd_requested: bool = False
    callback_scheduled_for: str | None = None
    demo_booked_for: str | None = None
    whatsapp_brochure_sent: bool = False
    transfer_requested: bool = False
    last_customer_utterance: str | None = None
    last_audible_agent_response: str | None = None
    silence_state: str = "IDLE"
    termination_requested: bool = False
    emotion_hint: str = "neutral"
    tool_actions: list[dict] = field(default_factory=list)
    interruption_count: int = 0
    user_turn_count: int = 0

    def observe_user_utterance(self, text: str) -> None:
        clean = text.strip()
        if not clean:
            return
        self.user_turn_count += 1
        self.last_customer_utterance = clean

        if is_termination_intent(clean):
            self.termination_requested = True
            self.silence_state = "TERMINATED"
            return

        self.silence_state = "WAITING_CALLER" if is_wait_request(clean) else "IDLE"

        for label, pat in _EMOTION_CUES.items():
            if pat.search(clean):
                self.emotion_hint = label
                break

    def observe_tool(self, name: str, args: dict, result: dict) -> None:
        self.tool_actions.append({"tool": name, "args": args, "result": result})
        if name == "mark_lead_qualification":
            self.live_category_hint = args.get("category") or self.live_category_hint
            self.live_sub_category = args.get("sub_category") or self.live_sub_category
        elif name == "mark_dnd":
            self.dnd_requested = True
            self.live_category_hint = "NOT_WILLING"
        elif name == "schedule_callback":
            self.callback_scheduled_for = args.get("preferred_time") or args.get("date_time")
        elif name == "book_demo_meeting":
            self.demo_booked_for = args.get("date_time")
            self.live_category_hint = "WILLING"
        elif name == "send_whatsapp_brochure":
            self.whatsapp_brochure_sent = True
        elif name == "transfer_to_human":
            self.transfer_requested = True
        elif name == "end_call":
            self.termination_requested = True
            self.call_status = "ENDING"
            self.silence_state = "TERMINATED"

    def record_interruption(self) -> None:
        self.interruption_count += 1

    def snapshot(self) -> dict:
        return asdict(self)
