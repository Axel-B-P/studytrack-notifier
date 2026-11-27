"""StudyTrack Notifier

Lee los datos de StudyTrack (Supabase) y envía mails por Gmail:
  - modo "daily":  recordatorio de inactividad + aviso de exámenes (7, 3 y 1 día antes)
  - modo "weekly": resumen semanal de estudio

Uso:
    python notifier.py daily
    python notifier.py weekly
    python notifier.py weekly --dry-run   # imprime en lugar de enviar
"""
import os
import sys
import smtplib
from datetime import date, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from zoneinfo import ZoneInfo
from datetime import datetime

import requests

TZ = ZoneInfo("America/Argentina/Cordoba")
EXAM_ALERT_DAYS = {7, 3, 1}
INACTIVITY_DAYS = {2, 5, 10}  # se avisa solo en estos días para no spamear

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
GMAIL_USER = os.environ.get("GMAIL_USER", "")
GMAIL_PASS = os.environ.get("GMAIL_APP_PASSWORD", "")

HEADERS = {"apikey": SERVICE_KEY, "Authorization": f"Bearer {SERVICE_KEY}"}


# ---------- Acceso a datos ----------
def rest(table: str, params: dict) -> list[dict]:
    r = requests.get(f"{SUPABASE_URL}/rest/v1/{table}", headers=HEADERS, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def get_users() -> list[dict]:
    r = requests.get(
        f"{SUPABASE_URL}/auth/v1/admin/users",
        headers=HEADERS,
        params={"per_page": 1000},
        timeout=30,
    )
    r.raise_for_status()
    return r.json().get("users", [])


def user_name(user: dict) -> str:
    meta = user.get("user_metadata") or {}
    return meta.get("nombre") or meta.get("name") or user["email"].split("@")[0]


# ---------- Cálculos ----------
def week_start(today: date) -> date:
    return today - timedelta(days=today.weekday())  # lunes


def streak(session_dates: set[date], today: date) -> int:
    day = today if today in session_dates else today - timedelta(days=1)
    count = 0
    while day in session_dates:
        count += 1
        day -= timedelta(days=1)
    return count


def fmt_hours(minutes: float) -> str:
    h, m = divmod(int(round(minutes)), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


# ---------- Email ----------
def send_email(to: str, subject: str, html: str, dry_run: bool) -> None:
    if dry_run:
        print(f"\n--- [DRY RUN] Para: {to} | Asunto: {subject}\n{html}\n")
        return
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"StudyTrack <{GMAIL_USER}>"
    msg["To"] = to
    msg.attach(MIMEText(html, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(GMAIL_USER, GMAIL_PASS)
        server.sendmail(GMAIL_USER, to, msg.as_string())
    print(f"Enviado a {to}: {subject}")


def wrap(title: str, body: str) -> str:
    return f"""
    <div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#1f2937">
      <h2 style="color:#4f46e5">📚 StudyTrack</h2>
      <h3>{title}</h3>
      {body}
      <p style="color:#9ca3af;font-size:12px;margin-top:24px">Mensaje automático de StudyTrack Notifier.</p>
    </div>"""


# ---------- Modo diario ----------
def run_daily(dry_run: bool) -> None:
    today = datetime.now(TZ).date()
    for user in get_users():
        uid, email, name = user["id"], user["email"], user_name(user)

        # 1) Exámenes próximos
        exams = rest("exams", {"select": "titulo,fecha,subjects(nombre)",
                               "user_id": f"eq.{uid}", "fecha": f"gte.{today}"})
        alerts = []
        for ex in exams:
            days_left = (date.fromisoformat(ex["fecha"]) - today).days
            if days_left in EXAM_ALERT_DAYS:
                subj = (ex.get("subjects") or {}).get("nombre", "")
                alerts.append((days_left, ex["titulo"], subj, ex["fecha"]))
        if alerts:
            items = "".join(
                f"<li><b>{t}</b> ({s}) — {d}: faltan <b>{n} día{'s' if n != 1 else ''}</b></li>"
                for n, t, s, d in sorted(alerts)
            )
            send_email(email, "⏰ Tenés exámenes cerca",
                       wrap(f"Hola {name}, no te olvides de tus exámenes", f"<ul>{items}</ul>"), dry_run)

        # 2) Inactividad
        since = today - timedelta(days=60)
        sessions = rest("study_sessions", {"select": "fecha", "user_id": f"eq.{uid}",
                                           "fecha": f"gte.{since}"})
        dates = {date.fromisoformat(s["fecha"]) for s in sessions}
        if dates:
            inactive = (today - max(dates)).days
            if inactive in INACTIVITY_DAYS:
                send_email(email, f"📖 Hace {inactive} días que no estudiás",
                           wrap(f"Hola {name}",
                                f"<p>Hace <b>{inactive} días</b> que no registrás una sesión de estudio. "
                                "Aunque sea 25 minutos hoy ayudan a retomar el ritmo. 💪</p>"), dry_run)


# ---------- Modo semanal ----------
def run_weekly(dry_run: bool) -> None:
    today = datetime.now(TZ).date()
    monday = week_start(today)
    for user in get_users():
        uid, email, name = user["id"], user["email"], user_name(user)

        subjects = rest("subjects", {"select": "id,nombre,meta_semanal_horas",
                                     "user_id": f"eq.{uid}", "archivada": "eq.false"})
        if not subjects:
            continue
        sessions = rest("study_sessions", {"select": "subject_id,fecha,duracion_minutos",
                                           "user_id": f"eq.{uid}",
                                           "fecha": f"gte.{today - timedelta(days=60)}"})

        week_min = {s["id"]: 0 for s in subjects}
        for s in sessions:
            if date.fromisoformat(s["fecha"]) >= monday and s["subject_id"] in week_min:
                week_min[s["subject_id"]] += s["duracion_minutos"]

        rows, pcts = "", []
        for s in subjects:
            goal_min = float(s["meta_semanal_horas"] or 0) * 60
            done = week_min[s["id"]]
            pct = (done / goal_min * 100) if goal_min else 0
            if goal_min:
                pcts.append((pct, s["nombre"]))
            icon = "✅" if goal_min and pct >= 100 else "🔸"
            rows += (f"<tr><td>{icon} {s['nombre']}</td><td>{fmt_hours(done)}</td>"
                     f"<td>{s['meta_semanal_horas']} h</td><td>{pct:.0f}%</td></tr>")

        total = sum(week_min.values())
        st = streak({date.fromisoformat(s["fecha"]) for s in sessions}, today)
        global_pct = sum(min(p, 100) for p, _ in pcts) / len(pcts) if pcts else 0
        weakest = min(pcts)[1] if pcts else None

        body = f"""
        <p>Total de la semana: <b>{fmt_hours(total)}</b> · Racha: <b>{st} día{'s' if st != 1 else ''}</b> 🔥 ·
           Cumplimiento de metas: <b>{global_pct:.0f}%</b></p>
        <table style="width:100%;border-collapse:collapse" cellpadding="6">
          <tr style="background:#eef2ff;text-align:left"><th>Materia</th><th>Estudiado</th><th>Meta</th><th>%</th></tr>
          {rows}
        </table>
        {f'<p>La materia más descuidada fue <b>{weakest}</b>. ¡Dale prioridad esta semana!</p>' if weakest else ''}
        """
        send_email(email, f"📊 Tu resumen semanal de estudio ({monday:%d/%m})",
                   wrap(f"Hola {name}, así te fue esta semana", body), dry_run)


# ---------- Main ----------
def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry_run = "--dry-run" in sys.argv
    mode = args[0] if args else ""
    if mode not in {"daily", "weekly"}:
        sys.exit("Uso: python notifier.py [daily|weekly] [--dry-run]")
    missing = [k for k, v in {"SUPABASE_URL": SUPABASE_URL, "SUPABASE_SERVICE_ROLE_KEY": SERVICE_KEY,
                              "GMAIL_USER": GMAIL_USER, "GMAIL_APP_PASSWORD": GMAIL_PASS}.items()
               if not v and not (dry_run and k.startswith("GMAIL"))]
    if missing:
        sys.exit(f"Faltan variables de entorno: {', '.join(missing)}")
    run_daily(dry_run) if mode == "daily" else run_weekly(dry_run)


if __name__ == "__main__":
    main()
