"""The station-51 document corpus the coach may answer from (synthetic demo data).

Every answer the coach gives must cite one of these documents. In production
these rows would be loaded read-only from the plant's WI / PFMEA / deviation /
alarm-table exports; here they are the same six documents the ShiftVoice
original demo used, plus four safety/verification sheets added in 2.0 so the
retriever has realistic competition for top-k.
"""
from __future__ import annotations

DOCS: list[dict] = [
    {
        "id": "WI-51-07",
        "rev": "Rev C",
        "sec": "Step 6",
        "title": "Bolt runner torque — station 51",
        "text": (
            "Step 6: tighten the B-pillar bracket bolt to 42 Nm (tolerance 2 Nm). "
            "The specification is 42 Nm and not 38 Nm because the bracket carries an e-coat layer that "
            "compresses under load; the September trial at 38 Nm produced a 0.4 mm joint gap after 48 hours."
        ),
        "terms": [
            "step", "torque", "nm", "bolt", "42", "38", "why", "bracket", "spec", "tighten",
            "runner", "토크", "볼트", "왜", "규정",
        ],
    },
    {
        "id": "PFMEA-51",
        "rev": "Rev 4",
        "sec": "Row 12",
        "title": "Joint gap failure mode",
        "text": (
            "Failure mode: joint gap above 0.3 mm at the B-pillar bracket. Effect: water ingress into the "
            "cavity, corrosion within two winters. Severity 8. Detection: torque trace per cycle, not visual inspection."
        ),
        "terms": [
            "joint", "gap", "corrosion", "water", "pfmea", "severity", "failure", "bolt", "feels",
            "bracket", "trace", "이음", "부식",
        ],
    },
    {
        "id": "DE-118",
        "rev": "Rev A",
        "sec": "—",
        "title": "Deviation — temporary torque 38 Nm",
        "text": (
            "Deviation DE-118 allowed 38 Nm from 14 to 21 November 2026 while the station torque wrench "
            "was recalibrated. The deviation expired on 21 November and the step returned to 42 Nm."
        ),
        "terms": [
            "deviation", "38", "nm", "temporary", "torque", "expired", "recalibrat", "예외", "편차",
            "일시", "만료",
        ],
    },
    {
        "id": "REP-4412",
        "rev": "—",
        "sec": "2026-11-04",
        "title": "Repair history — AL-412 on ST51-R2",
        "text": (
            "On 4 November 2026 the J2 brake relay was replaced on ST51-R2 after 19.4 V was measured at CN-04. "
            "The same relay failed on three of the last five AL-412 events on this robot."
        ),
        "terms": [
            "al-412", "al412", "relay", "brake", "j2", "repair", "history", "fault", "alarm", "19.4",
            "이력", "브레이크",
        ],
    },
    {
        "id": "AL-TAB",
        "rev": "Rev 2.1",
        "sec": "Sheet 3",
        "title": "Alarm table — AL-412",
        "text": (
            "AL-412: J2 brake release fault. The brake did not release within 400 ms of the release command, "
            "or the arm lost holding torque while the brake was released. Checks: supply voltage at CN-04, "
            "relay contact, then encoder offset."
        ),
        "terms": [
            "al-412", "al412", "alarm", "mean", "brake", "release", "fault", "what", "does", "알람",
            "경보", "뜻",
        ],
    },
    {
        "id": "TS-51",
        "rev": "Rev 2.1",
        "sec": "Node n1-n14",
        "title": "Troubleshooting sheet — station 51",
        "text": (
            "The station 51 troubleshooting sheet is compiled into a typed state graph of fourteen nodes "
            "with guards and safety classes; the coach walks it in the guided repair view."
        ),
        "terms": [
            "troubleshoot", "procedure", "graph", "step", "sequence", "order", "why", "this",
            "절차", "순서", "고장",
        ],
    },
    {
        "id": "LOTO-51",
        "rev": "Rev 1.2",
        "sec": "Section 2",
        "title": "Lockout/tagout — J2 axis, station 51",
        "text": (
            "Before any work inside the J2 axis envelope: place the controller in manual, verify servo off "
            "(drive disabled), confirm the fence is closed and locked, and fit the LOTO tag on the J2 axis "
            "isolator. All four are confirmed before the first mechanical action. If any cannot be confirmed, stop and call the team leader."
        ),
        "terms": [
            "lockout", "tagout", "loto", "axis", "j2", "manual", "servo", "fence", "interlock", "safety",
            "stop", "isolation", "잠금", "안전", "정지", "작업", "확인", "축", "작업", "확인", "축",
        ],
    },
    {
        "id": "WI-51-09",
        "rev": "Rev B",
        "sec": "Step 3",
        "title": "Torque trace evaluation — station 51",
        "text": (
            "Compare the torque trace of the last three cycles on the station. If the trace is flat and the "
            "bolt still feels loose, suspect the bracket or the bolt lot, stop the cycle, and call the team leader with the part number and lot. "
            "Do not re-tighten a bolt that already passed its trace window."
        ),
        "terms": [
            "trace", "torque", "feels", "loose", "bolt", "lot", "bracket", "three", "cycles", "flat",
            "different", "me", "part", "체결", "이상", "느낌",
        ],
    },
    {
        "id": "SAFE-51",
        "rev": "Rev 3",
        "sec": "Section 1",
        "title": "Stop-work and escalation rule",
        "text": (
            "Stop work and hand to a person when any of these is true: a safety-class item or interlock is involved; "
            "the observation is unclear after one closed question; the alarm code is not in the alarm table; "
            "or a measurement sits outside the stated limit. Escalation sends the procedure version, the node reached, "
            "every measurement and the documents cited to the team leader."
        ),
        "terms": [
            "stop", "escalate", "team", "leader", "unclear", "unknown", "alarm", "limit", "safety",
            "hand", "person", "정지", "보고", "팀장",
        ],
    },
    {
        "id": "CAL-51",
        "rev": "Rev A",
        "sec": "Sheet 2",
        "title": "Torque wrench calibration record — station 51",
        "text": (
            "The station 51 torque wrench was recalibrated on 20 November 2026 and the calibration sticker is valid "
            "until 20 February 2027. A wrench past its sticker date must be removed from the station and the team leader notified."
        ),
        "terms": [
            "calibrat", "wrench", "sticker", "valid", "date", "february", "recalibr", "torque",
            "교정", "렌치", "유효", "스티커", "언제", "스티커", "언제",
        ],
    },
]

IMPLEMENTED_PROCEDURES = {"TS-51-AL412": {"rev": "2.1", "nodes": 14}}
KNOWN_ALARM_CODES = {"AL-412"}
# Spec values the deterministic guard checks against (do not let a model override these)
SPEC_TORQUE_NM = {"WI-51-07": 42.0}
EXPIRED_DEVIATIONS = {"DE-118": {"allowed_nm": 38.0, "expired": "2026-11-21"}}
