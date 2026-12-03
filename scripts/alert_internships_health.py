"""Email the owner when the public collection needs a human.

Three lasting problems are reported, each at most once per repeat period:
- the collection fails and the site has not been updated for 2 hours;
- a source has had no successful collection for over 24 hours;
- a gate test will fail within 30 days (a fixture date is about to expire);
- a source was left out of the collection because its own tests fail.
A short message also says when a reported collection failure is over.
"""
from __future__ import annotations

import base64
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from internships_project import email_alerts

REPOSITORY = "caruanatheo-beep/Internships-Offres"
BRANCH = "notification-state"
STALE_AFTER = timedelta(hours=2)
REPEAT = {"collection": timedelta(hours=6), "sources": timedelta(days=1), "fixtures": timedelta(days=1),
          "skipped": timedelta(days=1)}


def snapshot_age(now: datetime, url: str) -> timedelta | None:
    try:
        with urlopen(Request(url, headers={"Cache-Control": "no-cache"}), timeout=12) as response:
            updated = datetime.fromisoformat(json.load(response)["updated"])
        return now - updated if updated.tzinfo else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def problems(*, collection_failed: bool, age: timedelta | None, failing_sources: list[str],
             fixtures_expiring: bool, skipped_sources: list[str] = ()) -> dict[str, str]:
    found = {}
    if skipped_sources:
        found["skipped"] = ("Collecte poursuivie sans " + ", ".join(skipped_sources)
                            + " : les tests de ces sources échouent. Les autres sources sont publiées ; "
                            "corriger le test ou la source.")
    if collection_failed and (age is None or age >= STALE_AFTER):
        since = f"{age.total_seconds() / 3600:.0f} h" if age else "une durée inconnue"
        found["collection"] = (f"La collecte échoue et le site n'est plus mis à jour depuis {since}. "
                               "Ouvrir le run ci-dessous pour voir l'étape en échec.")
    if failing_sources:
        found["sources"] = ("Aucune collecte réussie depuis plus de 24 h pour : " + ", ".join(failing_sources)
                            + ". Réparer ou arrêter ces sources (statut « blocked » dans source_coverage.py).")
    if fixtures_expiring:
        found["fixtures"] = ("Un test du contrôle avant collecte échouera dans moins de 30 jours "
                             "(date figée dans une fixture). Le corriger avant qu'il bloque toutes les collectes.")
    return found


def due(found: dict[str, str], sent: dict[str, str], now: datetime) -> list[str]:
    def last(key: str) -> datetime | None:
        try:
            return datetime.fromisoformat(sent[key])
        except (KeyError, ValueError, TypeError):
            return None
    return [key for key in found if (last(key) is None or now - last(key) >= REPEAT[key])]


class AlertState:
    """Last alert time per problem, kept beside the offer ledger on the state branch."""

    def __init__(self, token: str):
        import requests
        self.session = requests.Session()
        self.session.headers.update({"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"})
        self.url = f"https://api.github.com/repos/{REPOSITORY}/contents/health-alerts.json"
        self.sha = None

    def read(self) -> dict[str, str]:
        response = self.session.get(self.url, params={"ref": BRANCH}, timeout=30)
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        blob = response.json()
        self.sha = blob["sha"]
        document = json.loads(base64.b64decode(blob["content"]))
        return {k: v for k, v in document.items() if k in REPEAT and isinstance(v, str)} if isinstance(document, dict) else {}

    def write(self, sent: dict[str, str]) -> None:
        body = {"message": "Record collection health alerts", "branch": BRANCH,
                "author": {"name": "MarketDesk", "email": "314312316+caruanatheo-beep@users.noreply.github.com"},
                "content": base64.b64encode(json.dumps(sent, sort_keys=True).encode()).decode()}
        if self.sha:
            body["sha"] = self.sha
        self.session.put(self.url, json=body, timeout=30).raise_for_status()


def message(config, lines: list[str], run_url: str, subject: str) -> EmailMessage:
    mail = EmailMessage()
    mail["From"] = config.sender
    mail["To"] = config.recipient
    mail["Subject"] = subject
    mail.set_content("\n\n".join(lines + [f"Run : {run_url}"]))
    return mail


def main(now: datetime) -> int:
    results = os.environ.get("JOB_RESULTS", "").split()  # window, build, deploy
    found = problems(
        collection_failed="failure" in results,
        age=snapshot_age(now, os.environ["PUBLIC_OFFERS_URL"]),
        failing_sources=json.loads(os.environ.get("FAILING_SOURCES") or "[]"),
        fixtures_expiring=os.environ.get("FIXTURES_EXPIRING") == "true",
        skipped_sources=json.loads(os.environ.get("SKIPPED_SOURCES") or "[]"))
    state = AlertState(os.environ["GITHUB_TOKEN"])
    sent = state.read()
    send = due(found, sent, now)
    # Only a real collection and deployment proves recovery; a closed window proves nothing.
    recovered = "collection" in sent and results[1:3] == ["success", "success"]
    if not send and not recovered:
        print("Collection health: no new alert" + (f" ({', '.join(found)} already reported)" if found else ""))
        return 0
    config = email_alerts._configuration()
    if config is None:
        print("Collection health: email not configured")
        return 0
    run_url = os.environ.get("RUN_URL", "")
    if send:
        email_alerts._send_message(config, message(config, [found[key] for key in send], run_url,
                                                   "Alerte : collecte des offres à vérifier"))
        sent.update({key: now.isoformat() for key in send})
    if recovered:
        email_alerts._send_message(config, message(config, ["La collecte fonctionne de nouveau et le site est à jour."],
                                                   run_url, "Collecte des offres rétablie"))
        sent.pop("collection")
    state.write(sent)
    print(f"Collection health: alert sent ({', '.join(send) or 'recovery'})")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(datetime.now(timezone.utc)))
    except Exception as exc:
        # SMTP/provider errors can contain addresses or credentials. Do not print them.
        print(f"::warning::Collection health alert failed ({type(exc).__name__})")
        raise SystemExit(1)
