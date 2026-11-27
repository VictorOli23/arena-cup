import os
import random
import json
import sqlite3
import hashlib
import hmac
import secrets
from html import escape
from datetime import date, datetime
from zoneinfo import ZoneInfo
from typing import Any

import streamlit as st

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None


st.set_page_config(
    page_title="Arena Cup",
    page_icon="🏆",
    layout="wide",
    initial_sidebar_state="expanded",
)


ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
TIMEZONE = ZoneInfo("America/Sao_Paulo")
REGISTRATION_DEADLINE = datetime(2026, 11, 29, 15, 30, tzinfo=TIMEZONE)
DRAW_TIME = datetime(2026, 11, 29, 18, 0, tzinfo=TIMEZONE)
TOURNAMENT_DATE = date(2026, 11, 30)
TEAM_COUNT = 8
MIN_TEAM_SIZE = 8
MAX_TEAM_SIZE = 8
DATABASE_PATH = os.environ.get("ARENA_DATABASE_PATH", "arena_cup.db")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def database_connection() -> Any:
    if DATABASE_URL:
        if psycopg is None:
            raise RuntimeError(
                "A dependência psycopg não está instalada. "
                "Adicione-a ao requirements.txt antes de usar DATABASE_URL."
            )
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def execute_query(connection: Any, query: str, parameters: tuple[Any, ...] = ()) -> Any:
    if DATABASE_URL:
        query = query.replace("?", "%s")
    return connection.execute(query, parameters)


def initialize_database() -> None:
    with database_connection() as connection:
        execute_query(
            connection,
            """
            CREATE TABLE IF NOT EXISTS participants (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                gender TEXT NOT NULL,
                year TEXT NOT NULL
            )
            """
        )
        execute_query(
            connection,
            """
            CREATE TABLE IF NOT EXISTS app_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """,
        )
        execute_query(
            connection,
            """
            CREATE TABLE IF NOT EXISTS accounts (
                name_key TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                password_hash TEXT NOT NULL
            )
            """,
        )


def account_name_key(name: str) -> str:
    return " ".join(name.strip().casefold().split())


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, 310_000
    )
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, digest_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, 310_000
    )
    return hmac.compare_digest(actual, expected)


def create_account(name: str, password: str) -> bool:
    name = " ".join(name.strip().split())
    with database_connection() as connection:
        existing = execute_query(
            connection,
            "SELECT name_key FROM accounts WHERE name_key = ?",
            (account_name_key(name),),
        ).fetchone()
        if existing:
            return False
        execute_query(
            connection,
            """
            INSERT INTO accounts (name_key, name, password_hash)
            VALUES (?, ?, ?)
            """,
            (account_name_key(name), name, hash_password(password)),
        )
    return True


def authenticate_account(name: str, password: str) -> str | None:
    with database_connection() as connection:
        account = execute_query(
            connection,
            "SELECT name, password_hash FROM accounts WHERE name_key = ?",
            (account_name_key(name),),
        ).fetchone()
    if account and verify_password(password, account["password_hash"]):
        return account["name"]
    return None


def participant_by_name(name: str) -> dict[str, Any] | None:
    return next(
        (
            participant
            for participant in st.session_state.participants
            if account_name_key(participant["name"]) == account_name_key(name)
        ),
        None,
    )


def load_shared_state() -> None:
    with database_connection() as connection:
        rows = execute_query(
            connection,
            "SELECT id, name, gender, year FROM participants ORDER BY id"
        ).fetchall()
        st.session_state.participants = [dict(row) for row in rows]
        for key in ("teams", "matches", "bets", "audit_log", "bracket_size"):
            row = execute_query(
                connection,
                "SELECT value FROM app_state WHERE key = ?", (key,)
            ).fetchone()
            if row:
                st.session_state[key] = json.loads(row["value"])
        st.session_state.next_participant_id = max(
            [participant["id"] for participant in st.session_state.participants],
            default=0,
        ) + 1
        st.session_state.next_team_id = max(
            [team["id"] for team in st.session_state.teams], default=0
        ) + 1
        st.session_state.next_match_id = max(
            [match["id"] for match in st.session_state.matches], default=0
        ) + 1
        st.session_state.next_bet_id = max(
            [bet["id"] for bet in st.session_state.bets], default=0
        ) + 1


def save_shared_state() -> None:
    with database_connection() as connection:
        for key in ("teams", "matches", "bets", "audit_log", "bracket_size"):
            execute_query(
                connection,
                """
                INSERT INTO app_state (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, json.dumps(st.session_state[key], ensure_ascii=False)),
            )


def save_participant(participant: dict[str, Any]) -> None:
    with database_connection() as connection:
        execute_query(
            connection,
            """
            INSERT INTO participants (id, name, gender, year)
            VALUES (?, ?, ?, ?)
            """,
            (
                participant["id"],
                participant["name"],
                participant["gender"],
                participant["year"],
            ),
        )


def remove_participant(participant_id: int) -> None:
    with database_connection() as connection:
        execute_query(
            connection,
            "DELETE FROM participants WHERE id = ?",
            (participant_id,),
        )


def initialize_state() -> None:
    defaults: dict[str, Any] = {
        "participants": [],
        "teams": [],
        "matches": [],
        "bets": [],
        "audit_log": [],
        "admin_authenticated": False,
        "account_authenticated": False,
        "account_name": "",
        "entry_completed": False,
        "entry_profile": "",
        "entry_name": "",
        "entry_participant_id": None,
        "entry_mode": "login",
        "bracket_size": 0,
        "next_team_id": 1,
        "next_participant_id": 1,
        "next_match_id": 1,
        "next_bet_id": 1,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value
    if not st.session_state.get("shared_state_loaded"):
        initialize_database()
        load_shared_state()
        st.session_state.shared_state_loaded = True


def add_audit(message: str) -> None:
    st.session_state.audit_log.insert(
        0,
        {
            "data": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "ação": message,
        },
    )
    save_shared_state()


def current_time() -> datetime:
    return datetime.now(TIMEZONE)


def printable_table_html(
    title: str, headers: list[str], rows: list[list[Any]]
) -> str:
    header_html = "".join(f"<th>{escape(header)}</th>" for header in headers)
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>"
        for row in rows
    )
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>{escape(title)}</title>
  <style>
    body {{ color: #172033; font: 14px Arial, sans-serif; margin: 24px; }}
    h1 {{ font-size: 22px; }}
    table {{ border-collapse: collapse; width: 100%; }}
    th, td {{ border: 1px solid #667085; padding: 8px; text-align: left; }}
    th {{ background: #e8eef5; }}
    @media print {{
      body {{ margin: 12mm; }}
      tr {{ break-inside: avoid; }}
    }}
  </style>
</head>
<body>
  <h1>{escape(title)}</h1>
  <table>
    <thead><tr>{header_html}</tr></thead>
    <tbody>{rows_html}</tbody>
  </table>
</body>
</html>"""


def get_team(team_id: int) -> dict[str, Any] | None:
    return next(
        (team for team in st.session_state.teams if team["id"] == team_id),
        None,
    )


def team_label(team_id: int) -> str:
    if team_id is None:
        return "A definir"
    team = get_team(team_id)
    return team["name"] if team else "Equipe removida"


def bracket_size_for(team_count: int) -> int:
    size = 2
    while size < team_count:
        size *= 2
    return size


def registration_is_open() -> bool:
    return current_time() < REGISTRATION_DEADLINE


def draw_is_due() -> bool:
    return current_time() >= DRAW_TIME


def fallback_team_count(participant_count: int) -> int:
    if participant_count >= TEAM_COUNT * 7:
        return TEAM_COUNT
    return max(1, (participant_count + 7) // 8)


def team_sizes_for(participant_count: int, team_count: int) -> list[int]:
    base_size, remainder = divmod(participant_count, team_count)
    return [base_size + (1 if index < remainder else 0) for index in range(team_count)]


def balanced_participants(participants: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_year: dict[str, list[dict[str, Any]]] = {}
    for participant in participants:
        by_year.setdefault(participant["year"], []).append(participant)
    for year_participants in by_year.values():
        random.shuffle(year_participants)

    ordered: list[dict[str, Any]] = []
    year_groups = list(by_year.values())
    random.shuffle(year_groups)
    while any(year_groups):
        for year_group in year_groups:
            if year_group:
                ordered.append(year_group.pop())
    return ordered


def draw_teams() -> bool:
    participants = list(st.session_state.participants)
    if len(participants) < 8:
        st.error("São necessários pelo menos 8 atletas para formar uma equipe.")
        return False

    team_count = (
        TEAM_COUNT
        if len(participants) >= TEAM_COUNT * 7
        else fallback_team_count(len(participants))
    )
    sizes = team_sizes_for(len(participants), team_count)

    women = [participant for participant in participants if participant["gender"] == "Mulher"]
    men = [participant for participant in participants if participant["gender"] == "Homem"]
    teams = [
        {
            "id": index + 1,
            "name": f"Equipe {index + 1}",
            "members": [],
            "captain": "",
            "_year_counts": {},
        }
        for index in range(team_count)
    ]

    women_per_team = 2 if len(women) >= team_count * 2 else 1 if len(women) >= team_count else 0
    men_per_team = 2 if len(men) >= team_count * 2 else 1 if len(men) >= team_count else 0
    balanced_women = balanced_participants(women)
    balanced_men = balanced_participants(men)
    for team in teams:
        for _ in range(women_per_team):
            if balanced_women:
                participant = balanced_women.pop()
                team["members"].append(participant)
                team["_year_counts"][participant["year"]] = (
                    team["_year_counts"].get(participant["year"], 0) + 1
                )

    for team in teams:
        for _ in range(men_per_team):
            if balanced_men:
                participant = balanced_men.pop()
                team["members"].append(participant)
                team["_year_counts"][participant["year"]] = (
                    team["_year_counts"].get(participant["year"], 0) + 1
                )

    remaining = balanced_participants(balanced_women + balanced_men)
    for participant in remaining:
        available = [
            (team, size)
            for team, size in zip(teams, sizes)
            if len(team["members"]) < size
        ]
        min_year_count = min(
            team["_year_counts"].get(participant["year"], 0)
            for team, _ in available
        )
        available = [
            (team, size)
            for team, _ in available
            if team["_year_counts"].get(participant["year"], 0) == min_year_count
        ]
        min_size = min(len(team["members"]) for team, _ in available)
        candidates = [
            team for team, _ in available if len(team["members"]) == min_size
        ]
        team = random.choice(candidates)
        team["members"].append(participant)
        team["_year_counts"][participant["year"]] = (
            team["_year_counts"].get(participant["year"], 0) + 1
        )

    for team in teams:
        random.shuffle(team["members"])
        team["captain"] = random.choice(team["members"])["name"]
        team["year_counts"] = team["_year_counts"]
        team["members"] = [participant["name"] for participant in team["members"]]
        del team["_year_counts"]

    st.session_state.teams = teams
    st.session_state.next_team_id = team_count + 1
    add_audit(
        f"Sorteio automático realizado em {current_time().strftime('%d/%m/%Y às %H:%M')}: "
        f"{len(participants)} atletas distribuídos em {team_count} equipes"
        + (
            "."
            if len(participants) >= TEAM_COUNT * 7
            else " por falta de participantes suficientes."
        )
    )
    return True


def maybe_draw_teams() -> None:
    if (
        draw_is_due()
        and not st.session_state.teams
        and st.session_state.participants
    ):
        if draw_teams():
            create_random_matches()


@st.fragment(run_every="30s")
def scheduled_draw_check() -> None:
    load_shared_state()
    had_teams = bool(st.session_state.teams)
    maybe_draw_teams()
    if not had_teams and st.session_state.teams:
        st.rerun()


def match_label(match_id: int) -> str:
    match = next(
        (item for item in st.session_state.matches if item["id"] == match_id),
        None,
    )
    if not match:
        return "Jogo removido"
    return f"{team_label(match['team_a'])} × {team_label(match['team_b'])}"


def create_random_matches() -> None:
    if len(st.session_state.teams) < 2:
        st.warning("Cadastre pelo menos duas equipes para sortear os confrontos.")
        return

    if st.session_state.matches:
        st.warning("Já existe um sorteio. Use o botão de refazer para substituir os confrontos.")
        return

    team_ids = [team["id"] for team in st.session_state.teams]
    st.session_state.bracket_size = bracket_size_for(len(team_ids))
    team_ids += [None] * (st.session_state.bracket_size - len(team_ids))
    random.shuffle(team_ids)
    for index in range(0, len(team_ids), 2):
        team_a = team_ids[index]
        team_b = team_ids[index + 1]
        bye_team = team_a if team_b is None else team_b if team_a is None else None
        st.session_state.matches.append(
            {
                "id": st.session_state.next_match_id,
                "team_a": team_a,
                "team_b": team_b,
                "status": "Bye" if bye_team is not None else "Agendado",
                "winner": bye_team,
                "score": "",
            }
        )
        st.session_state.next_match_id += 1

    bye_count = sum(match["status"] == "Bye" for match in st.session_state.matches)
    add_audit(
        f"Chaveamento com {len(st.session_state.teams)} equipes criado "
        f"({st.session_state.bracket_size} vagas, {bye_count} bye(s))."
    )


def reset_matches() -> None:
    st.session_state.matches = []
    st.session_state.bets = []
    st.session_state.bracket_size = 0
    add_audit("Sorteio e apostas da rodada foram reiniciados.")


def render_bracket() -> None:
    if not st.session_state.matches:
        return

    st.markdown('<div class="section-title">Chaveamento da competição</div>', unsafe_allow_html=True)
    st.caption(
        f"{len(st.session_state.teams)} equipes inscritas em uma chave de "
        f"{st.session_state.bracket_size} vagas."
    )
    round_matches = st.session_state.matches
    round_number = 1
    while round_matches:
        columns = st.columns(len(round_matches))
        with columns[0]:
            st.markdown(f"**Rodada {round_number}**")
        for index, match in enumerate(round_matches):
            with columns[index]:
                team_a = team_label(match["team_a"])
                team_b = team_label(match["team_b"])
                if match["status"] == "Bye":
                    st.info(f"{team_a if match['team_a'] else team_b}\n\n**Bye**")
                elif match["status"] == "Finalizado":
                    st.success(
                        f"{team_a} × {team_b}\n\n"
                        f"Vencedor: **{team_label(match['winner'])}**"
                    )
                else:
                    st.container(border=True).write(f"{team_a} × {team_b}")

        if len(round_matches) == 1:
            break
        round_matches = [
            {"team_a": None, "team_b": None, "status": "A definir", "winner": None}
            for _ in range((len(round_matches) + 1) // 2)
        ]
        round_number += 1


def points_for_user(user: str) -> int:
    spent = sum(bet["amount"] for bet in st.session_state.bets if bet["user"] == user)
    won = sum(bet["payout"] for bet in st.session_state.bets if bet["user"] == user)
    return 1000 - spent + won


def register_bet(user: str, match_id: int, team_id: int, amount: int) -> None:
    if amount <= 0:
        st.error("Informe uma quantidade de pontos maior que zero.")
        return
    if amount > points_for_user(user):
        st.error("Saldo insuficiente para essa aposta.")
        return
    if any(
        bet["user"] == user and bet["match_id"] == match_id
        for bet in st.session_state.bets
    ):
        st.error("Você já apostou neste confronto.")
        return

    st.session_state.bets.append(
        {
            "id": st.session_state.next_bet_id,
            "user": user,
            "match_id": match_id,
            "team_id": team_id,
            "amount": amount,
            "payout": 0,
            "status": "Pendente",
        }
    )
    st.session_state.next_bet_id += 1
    add_audit(f"Aposta registrada por {user}.")
    st.success("Aposta registrada.")


def settle_bets(match: dict[str, Any]) -> None:
    if not match["winner"]:
        return
    for bet in st.session_state.bets:
        if bet["match_id"] != match["id"] or bet["status"] != "Pendente":
            continue
        if bet["team_id"] == match["winner"]:
            bet["payout"] = bet["amount"] * 2
            bet["status"] = "Vencedora"
        else:
            bet["status"] = "Perdida"


def render_header(show_intro: bool = True) -> None:
    st.markdown(
        """
        <style>
        :root {
            --arena-blue: #092c4c;
            --arena-blue-light: #0f4c81;
            --arena-orange: #f28c28;
            --arena-cream: #332315;
            --arena-surface: #151f2f;
            --arena-surface-raised: #1c293b;
            --arena-border: #2d4056;
            --arena-text: #f4f7fb;
            --arena-muted: #b7c5d6;
        }
        .stApp {
            background: #000000 !important;
            color: var(--arena-text);
        }
        [data-testid="stAppViewContainer"],
        [data-testid="stAppViewContainer"] > .main,
        [data-testid="stAppViewContainer"] .main .block-container {
            background: #000000 !important;
        }
        [data-testid="stAppViewContainer"] .main .block-container {
            color: var(--arena-text) !important;
        }
        [data-testid="stSidebar"] {
            background: #0a1c30 !important;
        }
        [data-testid="stSidebar"] * {
            color: #ffffff !important;
        }
        [data-testid="stHeader"] {
            background: rgba(11, 18, 32, .9);
        }
        [data-testid="stMetricValue"],
        [data-testid="stMetricLabel"],
        [data-testid="stMarkdownContainer"],
        [data-testid="stMarkdownContainer"] h1,
        [data-testid="stMarkdownContainer"] h2,
        [data-testid="stMarkdownContainer"] h3,
        [data-testid="stMarkdownContainer"] h4,
        label,
        p,
        li {
            color: var(--arena-text) !important;
        }
        [data-testid="stCaptionContainer"] {
            color: var(--arena-muted) !important;
        }
        [data-testid="stMetricValue"] {
            color: #ffffff !important;
        }
        [data-testid="stMetricLabel"] {
            color: var(--arena-muted) !important;
        }
        input,
        textarea,
        [data-baseweb="select"] > div,
        [data-baseweb="input"] > div,
        [data-testid="stNumberInput"] > div {
            background-color: var(--arena-surface) !important;
            color: var(--arena-text) !important;
            border-color: var(--arena-border) !important;
        }
        input::placeholder,
        textarea::placeholder {
            color: var(--arena-muted) !important;
        }
        [data-baseweb="popover"],
        [data-baseweb="menu"],
        [role="listbox"],
        [role="option"] {
            background-color: var(--arena-surface-raised) !important;
            color: var(--arena-text) !important;
        }
        [role="option"]:hover,
        [role="option"][aria-selected="true"] {
            background-color: #29415d !important;
        }
        [data-testid="stDataFrame"] {
            border: 1px solid var(--arena-border);
            border-radius: 10px;
            overflow: hidden;
        }
        [data-testid="stAlert"] {
            background-color: var(--arena-surface) !important;
            border-color: var(--arena-border) !important;
        }
        [data-testid="stAlert"] p {
            color: var(--arena-text) !important;
        }
        .arena-hero {
            background: linear-gradient(115deg, var(--arena-blue), var(--arena-blue-light));
            border-radius: 20px;
            color: white;
            padding: 1.5rem 1.8rem;
            margin: 0 0 1.25rem;
            box-shadow: 0 10px 24px rgba(9, 44, 76, .18);
        }
        .arena-hero h1 {
            margin: 0;
            font-size: clamp(2rem, 5vw, 3.2rem);
            letter-spacing: -.04em;
        }
        .arena-hero p {
            margin: .35rem 0 0;
            color: #dceeff;
            font-size: 1.05rem;
        }
        .section-title {
            border-left: 5px solid var(--arena-orange);
            color: var(--arena-text);
            font-size: 1.45rem;
            font-weight: 800;
            margin: 1.25rem 0 .75rem;
            padding-left: .75rem;
        }
        .team-card {
            background: var(--arena-surface);
            border: 1px solid var(--arena-border);
            border-top: 5px solid var(--arena-orange);
            border-radius: 14px;
            box-shadow: 0 6px 16px rgba(0, 0, 0, .24);
            min-height: 150px;
            padding: 1rem 1.1rem;
            margin-bottom: 1rem;
        }
        .team-card.highlight {
            border: 2px solid var(--arena-orange);
            border-top-width: 7px;
            background: var(--arena-cream);
        }
        .team-card h3 {
            color: var(--arena-text);
            margin: 0 0 .4rem;
        }
        .team-card .captain {
            color: #ffb05c;
            font-weight: 700;
            margin-bottom: .55rem;
        }
        .team-card .members {
            color: var(--arena-muted);
            font-size: .92rem;
            line-height: 1.5;
        }
        .match-card {
            background: var(--arena-surface);
            border: 1px solid var(--arena-border);
            border-left: 5px solid var(--arena-blue-light);
            border-radius: 12px;
            padding: .8rem 1rem;
            margin: .5rem 0;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    if show_intro:
        st.markdown(
            """
            <div class="arena-hero">
                <h1>🏆 Arena Cup</h1>
                <p>Torneio de handebol misto • integração, respeito e espírito esportivo</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.caption("Inscrição individual, sorteio automático de equipes e confrontos.")


def render_regulation() -> None:
    st.markdown('<div class="section-title">Regulamento Geral - Arena Cup</div>', unsafe_allow_html=True)
    st.markdown(
        """
        ### Identificação
        - **Instituição:** Centro Universitário Sagrado Coração — UNISAGRADO
        - **Curso:** Educação Física
        - **Disciplina:** Esportes Coletivos I
        - **Docente:** Professora Lígia Estronioli
        - **Participantes:** estudantes regularmente vinculados ao 1º, 2º, 3º e 4º anos
        - **Data:** 30 de novembro de 2026
        - **Horário:** 19h às 22h
        - **Local:** Quadra Poliesportiva da UNISAGRADO — Bauru/SP
        - **Formato:** 8 equipes de 8 participantes

        ### Objetivo
        Promover a integração entre estudantes de diferentes anos por meio do handebol misto,
        valorizando inclusão, cooperação, respeito e participação.

        ### 1. Organização
        O torneio será realizado em **30 de novembro de 2026**, na Quadra Poliesportiva da
        UNISAGRADO, com abertura prevista para as 19h e encerramento aproximado às 22h.

        ### 2. Participantes
        Poderão participar estudantes regularmente vinculados ao 1º, 2º, 3º e 4º anos do curso
        de Educação Física da UNISAGRADO, respeitado o período de inscrição definido pela organização.

        ### 3. Equipes e sorteio
        - Serão formadas **8 equipes**, cada uma com **exatamente 8 jogadores**, totalizando
          **64 participantes**.
        - Cada equipe deverá conter, obrigatoriamente, no mínimo **2 mulheres e 2 homens**.
          As demais vagas poderão ser preenchidas sem restrição de gênero.
        - O sorteio ocorre após o encerramento das inscrições e busca distribuir participantes
          entre os grupos e os quatro anos do curso.
        - Quando houver menos de 64 inscritos, a organização poderá formar o maior número
          possível de equipes com até 8 integrantes, reduzindo o número mínimo de mulheres
          e homens por equipe conforme a quantidade disponível.
        - Após o sorteio, não serão permitidas trocas de integrantes, salvo situação excepcional
          aprovada pela organização.
        - Em caso de número insuficiente ou excedente de inscritos, a comissão organizadora
          poderá ajustar manualmente os integrantes das equipes após o sorteio.
        - Não poderá participar atleta não inscrito ou vinculado a outra equipe.

        ### 4. Sistema de disputa
        O torneio será disputado em sistema eliminatório simples: quartas de final, semifinais,
        disputa de terceiro lugar e final. O vencedor de cada partida avança à fase seguinte.
        As equipes derrotadas nas semifinais disputam o terceiro lugar.

        ### 5. Duração das partidas
        - Cada partida terá duração de **10 minutos corridos**, em período único, sem intervalo.
        - O cronômetro será contínuo.
        - Paradas por lesão, atendimento ou situação excepcional poderão ser avaliadas pela
          arbitragem e pela organização.
        - Está previsto intervalo operacional de aproximadamente 10 minutos entre os horários
          de início das partidas.
        - A organização poderá ajustar os horários subsequentes em caso de atraso.

        ### 6. Composição em quadra e substituições
        - Cada equipe poderá manter até **7 jogadores em quadra simultaneamente**:
          6 jogadores de linha e 1 goleiro.
        - Os 8 integrantes inscritos poderão participar da partida.
        - As substituições serão livres, pela zona de substituição e conforme a regra oficial.

        ### 7. Regras técnicas
        Serão aplicadas as regras oficiais do handebol de quadra da IHF, edição vigente a partir
        de 1º de julho de 2025, exceto nas adaptações previstas neste regulamento.
        Entre outros aspectos, são observados manejo da bola, passos, drible, área do goleiro,
        contato físico, faltas, tiros livres, tiro de 7 metros, substituições e sanções disciplinares.

        ### 8. Empate
        - Como as partidas são eliminatórias, não poderá haver empate ao término dos 10 minutos.
        - Em caso de igualdade, ocorrerá uma série de **3 cobranças de tiro de 7 metros** para
          cada equipe, alternadas e executadas por jogadores diferentes.
        - Persistindo a igualdade, haverá cobranças alternadas, uma por equipe, até que uma
          obtenha vantagem após o mesmo número de tentativas.

        ### 9. Conduta e respeito
        - Todos devem respeitar colegas, adversários, arbitragem, organização e público.
        - Não serão tolerados atos de discriminação, constrangimento, violência, intimidação ou
          desrespeito relacionados a gênero, identidade, expressão, habilidade ou outra característica.
        - Condutas antidesportivas estão sujeitas às sanções das regras e às medidas disciplinares
          da organização.
        - A arbitragem poderá interromper a partida para preservar a integridade física e o respeito.

        ### 10. Materiais e uniformes
        Os participantes deverão utilizar roupas esportivas adequadas e calçados apropriados para
        quadra. Recomenda-se que cada equipe utilize camisetas ou coletes de cor semelhante.
        É proibido utilizar objetos que ofereçam risco, como relógios, correntes, brincos grandes
        ou acessórios rígidos.

        ### 11. Responsabilidade e segurança
        Cada participante deverá informar previamente à organização qualquer condição que exija
        atenção. A organização deve manter acesso desobstruído à quadra, água disponível e um
        procedimento para acionamento de atendimento em caso de emergência.
        A participação pressupõe respeito às orientações de segurança e da arbitragem.

        ### 12. Decisões finais
        Situações não previstas serão resolvidas pela comissão organizadora, em diálogo com a
        docente responsável, considerando segurança, inclusão, igualdade de condições e espírito
        esportivo.

        ### Programação geral
        - **19h00–19h15:** recepção, conferência das equipes e abertura oficial.
        - **19h15–21h45:** realização das oito partidas.
        - **21h45–22h00:** encerramento, agradecimentos e registro coletivo.

        ### Referências
        INTERNATIONAL HANDBALL FEDERATION (IHF). *Rules of the Game: Indoor Handball.*
        Edição vigente a partir de 1º de julho de 2025.
        Disponível em: https://www.ihf.info/sites/default/files/2025-07/09A%20-%20Rules%20of%20the%20Game_Indoor%20Handball_E.pdf
        """,
        unsafe_allow_html=False,
    )


def render_registration_page() -> None:
    st.header("Inscrição no torneio")
    if st.session_state.teams or st.session_state.matches:
        st.warning("As inscrições estão bloqueadas porque o sorteio já foi realizado.")
        return
    existing = participant_by_name(st.session_state.account_name)
    if existing:
        st.success(
            f"Você já está inscrito como **{existing['name']}**. "
            "Não é possível realizar uma segunda inscrição."
        )
        return
    if not registration_is_open():
        st.error("As inscrições foram encerradas em 29/11/2026 às 15:30.")
        return
    st.write("Complete seus dados uma única vez para participar do sorteio das equipes.")
    with st.form("competitor_registration"):
        participant_gender = st.selectbox(
            "Gênero para composição das equipes", ["Mulher", "Homem"]
        )
        participant_year = st.selectbox(
            "Ano do curso", ["1º ano", "2º ano", "3º ano", "4º ano"]
        )
        submitted = st.form_submit_button("Confirmar inscrição", type="primary")
    if submitted:
        participant = {
            "id": st.session_state.next_participant_id,
            "name": st.session_state.account_name,
            "gender": participant_gender,
            "year": participant_year,
        }
        st.session_state.participants.append(participant)
        save_participant(participant)
        st.session_state.entry_participant_id = participant["id"]
        st.session_state.next_participant_id += 1
        add_audit(f"Atleta {participant['name']} realizou cadastro individual.")
        st.success("Inscrição realizada com sucesso.")
        st.rerun()


def render_results_page() -> None:
    st.header("Resultados do sorteio")
    if not st.session_state.teams:
        st.info("Os resultados aparecerão automaticamente após o sorteio das equipes.")
        return

    st.success("Sorteio realizado! As equipes foram formadas com participantes das quatro turmas.")
    for row_start in range(0, len(st.session_state.teams), 2):
        team_columns = st.columns(2)
        for column, team in zip(
            team_columns, st.session_state.teams[row_start : row_start + 2]
        ):
            members = ", ".join(escape(member) for member in team["members"])
            year_summary = " • ".join(
                f"{year}: {count}"
                for year, count in sorted(team.get("year_counts", {}).items())
            )
            with column:
                st.markdown(
                    f"""
                    <div class="team-card">
                        <h3>{escape(team['name'])}</h3>
                        <div class="captain">⭐ Capitão: {escape(team['captain'])}</div>
                        <div class="members"><b>{len(team['members'])} atletas</b><br>
                        {members}<br><small>{escape(year_summary)}</small></div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )


@st.dialog("Regulamento - Arena Cup")
def render_regulation_dialog() -> None:
    render_regulation()
    if st.button("Entendi e concordo", type="primary", width="stretch"):
        st.rerun()


@st.dialog("Área administrativa")
def render_admin_dialog() -> None:
    st.caption("Acesso restrito à comissão organizadora.")
    with st.form("admin_entry"):
        admin_password = st.text_input("Senha do administrador", type="password")
        submitted = st.form_submit_button("Entrar", type="primary", width="stretch")
    if submitted:
        if not ADMIN_PASSWORD:
            st.error("O painel administrativo ainda não foi configurado.")
        elif admin_password == ADMIN_PASSWORD:
            st.session_state.admin_authenticated = True
            st.session_state.entry_profile = "Administrador"
            st.session_state.entry_name = "Administrador"
            st.session_state.entry_completed = True
            st.rerun()
        else:
            st.error("Senha administrativa incorreta.")


def render_entry_screen() -> bool:
    if st.session_state.entry_completed:
        return True

    st.markdown(
        """
        <style>
        [data-testid="stMainBlockContainer"] {
            padding-top: .35rem !important;
        }
        [data-testid="stMainBlockContainer"] [data-testid="stHorizontalBlock"]:first-of-type {
            margin-top: 0 !important;
        }
        [data-testid="stMainBlockContainer"] [data-testid="stBaseButton-secondary"] {
            background: transparent !important;
            border: none !important;
            box-shadow: none !important;
            color: #dbeafe !important;
            padding: .2rem .35rem !important;
        }
        [data-testid="stMainBlockContainer"] [data-testid="stBaseButton-secondary"]:hover {
            background: transparent !important;
            color: #38bdf8 !important;
        }
        .arena-entry-banner {
            background: transparent;
            border: none;
            box-shadow: none;
            padding: .35rem 1.25rem;
            text-align: center;
            margin: .45rem 0 1rem;
        }
        .arena-entry-banner h1 {
            color: #ffffff;
            font-size: clamp(2.2rem, 5vw, 4rem);
            letter-spacing: -.04em;
            margin: 0;
        }
        .arena-entry-banner p {
            color: #94a3b8;
            margin: .45rem 0 0;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        """
        <div class="arena-entry-banner">
            <h1>🏆 Arena Cup</h1>
            <p>Torneio de handebol misto • integração, respeito e espírito esportivo</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div style="text-align:center;color:#94a3b8;font-size:.9rem;">'
        'Inscrição individual, sorteio automático de equipes e confrontos.'
        '</div>',
        unsafe_allow_html=True,
    )

    left, center, right = st.columns([1, 1.15, 1])
    with center:
        with st.container(border=True):
            st.markdown(
                '<div style="text-align:center;">'
                '<div style="font-size:1.35rem;font-weight:800;">Acesso ao Arena Cup</div>'
                '<div style="color:#94a3b8;font-size:.85rem;margin-top:.25rem;">'
                'Entre com suas credenciais de atleta participante'
                '</div></div>',
                unsafe_allow_html=True,
            )

            if st.session_state.entry_mode == "register":
                st.markdown(
                    '<div style="text-align:center;font-weight:700;color:#38bdf8;margin:.8rem 0;">'
                    'Registre-se</div>',
                    unsafe_allow_html=True,
                )
                with st.form("account_creation"):
                    name = st.text_input("Nome completo")
                    gender = st.selectbox("Gênero", ["Mulher", "Homem"])
                    year = st.selectbox("Ano do curso", ["1º ano", "2º ano", "3º ano", "4º ano"])
                    password = st.text_input("Senha", type="password")
                    password_confirmation = st.text_input("Confirme a senha", type="password")
                    submitted = st.form_submit_button(
                        "Concluir inscrição", type="primary", width="stretch"
                    )
                if submitted:
                    if len(" ".join(name.split())) < 3:
                        st.error("Informe seu nome completo.")
                    elif len(password) < 6:
                        st.error("A senha deve ter pelo menos 6 caracteres.")
                    elif password != password_confirmation:
                        st.error("As senhas não conferem.")
                    elif not registration_is_open():
                        st.error("As inscrições foram encerradas.")
                    elif participant_by_name(name):
                        st.error("Já existe uma inscrição com esse nome.")
                    elif not create_account(name, password):
                        st.error("Já existe uma conta com esse nome.")
                    else:
                        participant = {
                            "id": st.session_state.next_participant_id,
                            "name": " ".join(name.strip().split()),
                            "gender": gender,
                            "year": year,
                        }
                        st.session_state.participants.append(participant)
                        save_participant(participant)
                        st.session_state.next_participant_id += 1
                        st.session_state.account_authenticated = True
                        st.session_state.account_name = participant["name"]
                        st.session_state.entry_name = participant["name"]
                        st.session_state.entry_profile = "Competidor"
                        st.session_state.entry_participant_id = participant["id"]
                        st.session_state.entry_completed = True
                        add_audit(f"Atleta {participant['name']} realizou cadastro individual.")
                        st.success("Inscrição realizada com sucesso.")
                        st.rerun()

                if st.button("Voltar para o login", key="back_from_register", width="stretch"):
                    st.session_state.entry_mode = "login"
                    st.rerun()
            else:
                st.markdown(
                    '<div style="text-align:center;font-weight:700;color:#38bdf8;margin:.8rem 0;">'
                    'Login</div>',
                    unsafe_allow_html=True,
                )
                with st.form("account_login"):
                    name = st.text_input("Nome completo")
                    password = st.text_input("Senha", type="password")
                    submitted = st.form_submit_button("Entrar", type="primary", width="stretch")
                if submitted:
                    authenticated_name = authenticate_account(name, password)
                    if authenticated_name:
                        st.session_state.account_authenticated = True
                        st.session_state.account_name = authenticated_name
                        st.session_state.entry_name = authenticated_name
                        st.session_state.entry_profile = "Competidor"
                        existing = participant_by_name(authenticated_name)
                        st.session_state.entry_participant_id = existing["id"] if existing else None
                        st.session_state.entry_completed = True
                        st.rerun()
                    else:
                        st.error("Nome ou senha inválidos.")

                st.markdown(
                    '<div style="text-align:center;color:#94a3b8;font-size:.85rem;margin-top:.8rem;">'
                    'Ainda não tem cadastro?'
                    '</div>',
                    unsafe_allow_html=True,
                )
                if st.button("Registre-se", key="open_register", width="stretch"):
                    st.session_state.entry_mode = "register"
                    st.rerun()

                entry_extra = st.columns(2)
                with entry_extra[0]:
                    if st.button("Regulamento", key="open_regulation", width="stretch"):
                        render_regulation_dialog()
                        return False
                with entry_extra[1]:
                    if st.button("Área administrativa", key="open_admin", width="stretch"):
                        render_admin_dialog()
                        return False

    return False


initialize_state()
scheduled_draw_check()
render_header(show_intro=False)
if not render_entry_screen():
    st.stop()

render_header(show_intro=True)
with st.sidebar:
    st.header("Navegação")
    st.caption(f"{st.session_state.entry_profile}: {st.session_state.entry_name}")
    if st.button("Trocar participante", use_container_width=True):
        st.session_state.entry_completed = False
        st.session_state.entry_profile = ""
        st.session_state.entry_name = ""
        st.session_state.entry_participant_id = None
        st.session_state.entry_mode = "login"
        st.session_state.admin_authenticated = False
        st.session_state.account_authenticated = False
        st.session_state.account_name = ""
        st.rerun()
    st.divider()
    if st.session_state.entry_profile == "Competidor":
        first_page = "Resultados" if st.session_state.teams else "Inscrição"
        available_pages = [first_page, "Apostas", "Regulamento"]
    elif st.session_state.entry_profile == "Administrador":
        available_pages = ["Painel administrativo", "Regulamento"]
    else:
        available_pages = ["Confrontos e apostas", "Regulamento"]
    page = st.radio(
        "Ir para",
        available_pages,
        label_visibility="collapsed",
    )
    st.divider()
    if st.session_state.entry_profile == "Administrador":
        st.metric("Atletas inscritos", len(st.session_state.participants))
    st.metric("Confrontos", len(st.session_state.matches))

if page == "Regulamento":
    render_regulation()
elif page == "Resultados":
    render_results_page()
elif page == "Inscrição":
    render_registration_page()
elif page in ("Tela principal", "Confrontos e apostas", "Apostas"):
    st.markdown('<div class="section-title">Painel do torneio</div>', unsafe_allow_html=True)
    metric_a, metric_b, metric_c = st.columns(3)
    with metric_a:
        st.metric("Equipes", len(st.session_state.teams) or "—", "8 previstas")
    with metric_b:
        st.metric("Atletas", len(st.session_state.participants) or "—")
    with metric_c:
        st.metric("Confrontos", len(st.session_state.matches) or "—")
    if registration_is_open():
        st.info(
            "Inscrições abertas até 29/11/2026 às 15:30. "
            "O sorteio automático das equipes e dos jogos ocorrerá às 18:00."
        )
    elif not draw_is_due():
        st.warning(
            "Inscrições encerradas. O sorteio automático ocorrerá em "
            "29/11/2026 às 18:00."
        )
    if st.session_state.teams:
        participant_team = next(
            (
                team
                for team in st.session_state.teams
                if st.session_state.entry_name in team["members"]
            ),
            None,
        )
        if participant_team:
            st.success(f"Você caiu na **{participant_team['name']}**.")
        st.markdown('<div class="section-title">Equipes sorteadas</div>', unsafe_allow_html=True)
        for row_start in range(0, len(st.session_state.teams), 2):
            team_columns = st.columns(2)
            for column, team in zip(team_columns, st.session_state.teams[row_start : row_start + 2]):
                is_my_team = bool(participant_team and team["id"] == participant_team["id"])
                members = ", ".join(escape(member) for member in team["members"])
                highlight = " highlight" if is_my_team else ""
                marker = " • SUA EQUIPE" if is_my_team else ""
                with column:
                    st.markdown(
                        f"""
                        <div class="team-card{highlight}">
                            <h3>{escape(team['name'])}{marker}</h3>
                            <div class="captain">⭐ Capitão: {escape(team['captain'])}</div>
                            <div class="members"><b>{len(team['members'])} atletas</b><br>{members}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
    else:
        st.info("As equipes e os confrontos aparecerão aqui após o sorteio automático.")

    st.markdown('<div class="section-title">Confrontos e apostas</div>', unsafe_allow_html=True)
    if not st.session_state.teams:
        st.info(
            f"As equipes serão sorteadas automaticamente em "
            "29/11/2026 às 18:00, após o encerramento das inscrições."
        )
    user = st.text_input(
        "Seu nome",
        value=st.session_state.entry_name,
        placeholder="Digite seu nome para participar das apostas",
        key="current_bettor",
    ).strip()
    if user:
        st.success(f"Olá, {user}! Seu saldo inicial é de 1.000 pontos virtuais.")
    else:
        st.info("Digite seu nome acima para habilitar o registro das apostas.")

    if not st.session_state.matches:
        st.info("A chave de 8 equipes será liberada após o sorteio automático.")
    else:
        render_bracket()
        st.metric("Saldo de pontos virtuais", points_for_user(user) if user else 1000)

        for match in st.session_state.matches:
            team_a = team_label(match["team_a"])
            team_b = team_label(match["team_b"])
            with st.container(border=True):
                st.markdown(
                    f'<div class="match-card"><b>{escape(team_a)} &nbsp; × &nbsp; '
                    f'{escape(team_b)}</b></div>',
                    unsafe_allow_html=True,
                )
                if match["status"] == "Bye":
                    st.info(f"{team_label(match['winner'])} avançou automaticamente por bye.")
                    continue
                if match["status"] == "Finalizado":
                    st.success(f"Resultado: {team_label(match['winner'])} venceu ({match['score']}).")
                    continue
                with st.form(f"bet_{match['id']}"):
                    choice = st.radio("Apostar em", [match["team_a"], match["team_b"]], format_func=team_label)
                    amount = st.number_input("Pontos", min_value=1, max_value=1000, value=100, step=10)
                    bet_submitted = st.form_submit_button("Registrar aposta")
                if bet_submitted:
                    if not user.strip():
                        st.error("Informe sua identificação antes de apostar.")
                    else:
                        register_bet(user.strip(), match["id"], choice, int(amount))

        if st.session_state.bets:
            st.subheader("Minhas apostas")
            selected_user = st.text_input("Consultar apostas de", key="bet_history_user")
            rows = [
                {
                    "Confronto": f"{team_label(bet['team_id'])}",
                    "Pontos": bet["amount"],
                    "Status": bet["status"],
                    "Retorno": bet["payout"],
                }
                for bet in st.session_state.bets
                if selected_user and bet["user"].casefold() == selected_user.strip().casefold()
            ]
            if rows:
                st.dataframe(rows, use_container_width=True, hide_index=True)
            elif selected_user:
                st.info("Nenhuma aposta encontrada para esse usuário.")

else:
    st.header("Painel administrativo")
    if not st.session_state.admin_authenticated:
        st.write("Área restrita para lançar resultados e gerenciar a rodada.")
        with st.form("admin_login"):
            password = st.text_input("Senha administrativa", type="password")
            login = st.form_submit_button("Entrar")
        if login:
            if not ADMIN_PASSWORD:
                st.error("O painel administrativo ainda não foi configurado.")
            elif password == ADMIN_PASSWORD:
                st.session_state.admin_authenticated = True
                st.rerun()
            else:
                st.error("Senha inválida.")
    else:
        if st.button("Sair da área administrativa"):
            st.session_state.admin_authenticated = False
            st.rerun()

        participant_count = len(st.session_state.participants)
        if participant_count < TEAM_COUNT * MAX_TEAM_SIZE:
            st.warning(
                f"Há {participant_count} inscrições para {TEAM_COUNT * MAX_TEAM_SIZE} "
                "vagas previstas (8 equipes de 8). Revise e edite manualmente as equipes "
                "após o sorteio para ajustar a distribuição."
            )
            if st.session_state.teams:
                team_sizes = [
                    {"Equipe": team["name"], "Pessoas": len(team["members"])}
                    for team in st.session_state.teams
                ]
                st.caption("Quantidade atual de pessoas por equipe:")
            elif participant_count >= MIN_TEAM_SIZE:
                estimated_team_count = (
                    TEAM_COUNT
                    if participant_count >= TEAM_COUNT * 7
                    else fallback_team_count(participant_count)
                )
                team_sizes = [
                    {
                        "Equipe": f"Equipe {index + 1}",
                        "Pessoas": size,
                    }
                    for index, size in enumerate(
                        team_sizes_for(participant_count, estimated_team_count)
                    )
                ]
                st.caption(
                    "Distribuição estimada por equipe se o sorteio fosse realizado agora:"
                )
            else:
                team_sizes = []
                st.info(
                    f"São necessários pelo menos {MIN_TEAM_SIZE} inscritos para formar "
                    "equipes; a quantidade por equipe será exibida após o sorteio."
                )
            if team_sizes:
                st.dataframe(team_sizes, use_container_width=True, hide_index=True)

        st.subheader("Exportar para impressão")
        st.caption(
            "Baixe os arquivos HTML e abra-os no navegador para imprimir ou salvar como PDF."
        )
        team_rows = [
            [
                team["name"],
                team["captain"],
                ", ".join(team["members"]),
                len(team["members"]),
            ]
            for team in st.session_state.teams
        ]
        st.download_button(
            "Baixar equipes",
            data=printable_table_html(
                "Equipes sorteadas",
                ["Equipe", "Capitão", "Integrantes", "Atletas"],
                team_rows,
            ),
            file_name="arena-cup-equipes.html",
            mime="text/html; charset=utf-8",
            disabled=not st.session_state.teams,
        )
        match_rows = [
            [
                match["id"],
                team_label(match["team_a"]),
                team_label(match["team_b"]),
                match["status"],
            ]
            for match in st.session_state.matches
        ]
        st.download_button(
            "Baixar jogos sorteados",
            data=printable_table_html(
                "Jogos sorteados",
                ["Jogo", "Equipe 1", "Equipe 2", "Situação"],
                match_rows,
            ),
            file_name="arena-cup-jogos.html",
            mime="text/html; charset=utf-8",
            disabled=not st.session_state.matches,
        )

        st.subheader("Inscritos")
        inscritos_tab, turmas_tab = st.tabs(["Lista completa", "Inscritos por turma"])

        with inscritos_tab:
            if st.session_state.participants:
                st.dataframe(
                    [
                        {
                            "Nome": participant["name"],
                            "Gênero": participant["gender"],
                            "Ano": participant["year"],
                        }
                        for participant in st.session_state.participants
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.info("Nenhum participante inscrito.")

        with turmas_tab:
            if st.session_state.participants:
                years = ["1º ano", "2º ano", "3º ano", "4º ano"]
                counts = {
                    year: sum(
                        1
                        for participant in st.session_state.participants
                        if participant["year"] == year
                    )
                    for year in years
                }
                year_columns = st.columns(len(years))
                for column, year in zip(year_columns, years):
                    with column:
                        st.metric(year, counts[year])

                st.dataframe(
                    [
                        {"Turma": year, "Quantidade": counts[year]}
                        for year in years
                    ],
                    use_container_width=True,
                    hide_index=True,
                )

                for year in years:
                    names = [
                        participant["name"]
                        for participant in st.session_state.participants
                        if participant["year"] == year
                    ]
                    with st.expander(f"{year} — {len(names)} inscrito(s)", expanded=False):
                        if names:
                            for name in names:
                                st.write(f"- {name}")
                        else:
                            st.caption("Nenhum inscrito nesta turma.")
            else:
                st.info("Nenhum participante inscrito.")

        st.subheader("Gerenciar inscrições")
        if st.session_state.matches:
            st.warning(
                "O chaveamento já foi criado. As inscrições e equipes estão bloqueadas "
                "para preservar a integridade da competição."
            )
        elif st.session_state.teams:
            st.info("O sorteio das equipes já foi realizado; as inscrições estão bloqueadas.")
        else:
            st.caption(
                f"{len(st.session_state.participants)} atletas inscritos. "
                "Remova inscrições duplicadas ou incorretas antes da data do sorteio."
            )
            for participant in st.session_state.participants:
                participant_col, action_col = st.columns([5, 1])
                with participant_col:
                    st.write(
                        f"**{participant['name']}** — "
                        f"{participant['gender']}, {participant['year']}"
                    )
                with action_col:
                    if st.button("Excluir", key=f"delete_participant_{participant['id']}"):
                        st.session_state.participants = [
                            item
                            for item in st.session_state.participants
                            if item["id"] != participant["id"]
                        ]
                        remove_participant(participant["id"])
                        save_shared_state()
                        add_audit(f"Inscrição de {participant['name']} excluída pelo administrador.")
                        st.success(f"Inscrição de {participant['name']} excluída.")
                        st.rerun()

        if st.session_state.teams:
            st.subheader("Editar equipes após o sorteio")
            st.caption(
                "Use este ajuste para corrigir equipes incompletas ou equilibrar a composição "
                "de gênero e turmas manualmente."
            )
            team_options = {
                team["name"]: team["id"]
                for team in st.session_state.teams
            }
            all_members = sorted(
                {
                    member
                    for team in st.session_state.teams
                    for member in team["members"]
                }
            )
            with st.form("move_team_member"):
                member = st.selectbox("Atleta", all_members)
                destination_name = st.selectbox(
                    "Mover para",
                    list(team_options),
                )
                move_member = st.form_submit_button("Mover atleta", type="primary")
            if move_member:
                destination = get_team(team_options[destination_name])
                source = next(
                    (
                        team
                        for team in st.session_state.teams
                        if member in team["members"]
                    ),
                    None,
                )
                if source and destination and source["id"] != destination["id"]:
                    participant_data = next(
                        (
                            participant
                            for participant in st.session_state.participants
                            if participant["name"] == member
                        ),
                        None,
                    )
                    participant_year = participant_data["year"] if participant_data else ""
                    source["members"].remove(member)
                    destination["members"].append(member)
                    if participant_year:
                        source["year_counts"][participant_year] = max(
                            source["year_counts"].get(participant_year, 0) - 1,
                            0,
                        )
                        destination["year_counts"][participant_year] = (
                            destination["year_counts"].get(participant_year, 0) + 1
                        )
                    if source["captain"] == member:
                        source["captain"] = source["members"][0] if source["members"] else ""
                    if not destination["captain"]:
                        destination["captain"] = member
                    save_shared_state()
                    add_audit(
                        f"Administrador moveu {member} de {source['name']} "
                        f"para {destination['name']}."
                    )
                    st.success(f"{member} foi movido para {destination['name']}.")
                    st.rerun()
                elif source and destination:
                    st.info(f"{member} já pertence a {destination['name']}.")

            for team in st.session_state.teams:
                if not team["members"]:
                    continue
                captain = st.selectbox(
                    f"Capitão — {team['name']}",
                    team["members"],
                    index=team["members"].index(team["captain"])
                    if team["captain"] in team["members"]
                    else 0,
                    key=f"captain_{team['id']}",
                )
                if captain != team["captain"]:
                    team["captain"] = captain
                    save_shared_state()
                    add_audit(
                        f"Administrador definiu {captain} como capitão da {team['name']}."
                    )
                    st.success(f"{captain} definido como capitão da {team['name']}.")

        st.subheader("Lançar resultados")
        for match in st.session_state.matches:
            if match["status"] == "Bye":
                st.info(f"{team_label(match['winner'])} avançou automaticamente por bye.")
                continue
            with st.form(f"result_{match['id']}"):
                winner = st.selectbox(
                    f"Vencedor — {team_label(match['team_a'])} × {team_label(match['team_b'])}",
                    [match["team_a"], match["team_b"]],
                    format_func=team_label,
                    index=0 if not match["winner"] else [match["team_a"], match["team_b"]].index(match["winner"]),
                )
                score = st.text_input("Placar", value=match["score"], placeholder="Ex.: 2 x 1")
                save_result = st.form_submit_button("Salvar resultado")
            if save_result:
                match["winner"] = winner
                match["score"] = score.strip() or "Placar não informado"
                match["status"] = "Finalizado"
                settle_bets(match)
                add_audit(
                    f"Resultado ajustado manualmente: {team_label(winner)} venceu "
                    f"{team_label(match['team_a'])} x {team_label(match['team_b'])}."
                )
                st.success("Resultado salvo e apostas liquidadas.")

        st.subheader("Apostas registradas")
        if st.session_state.bets:
            st.dataframe(
                [
                    {
                        "Apostador": bet["user"],
                        "Jogo": match_label(bet["match_id"]),
                        "Equipe escolhida": team_label(bet["team_id"]),
                        "Pontos": bet["amount"],
                        "Status": bet["status"],
                    }
                    for bet in st.session_state.bets
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("Nenhuma aposta registrada.")

        st.subheader("Log de auditoria")
        if st.session_state.audit_log:
            st.dataframe(st.session_state.audit_log, use_container_width=True, hide_index=True)
        else:
            st.info("Nenhuma ação registrada.")
