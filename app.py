import io
import math
import os
import shutil
import chess
import chess.engine
import chess.pgn
import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="Moneyball Chess — 15 Player Styles", layout="wide")

HEADERS = {"User-Agent": "MoneyballChess/7.14"}

EXTENDED_CENTER = {
    chess.C3, chess.D3, chess.E3, chess.F3,
    chess.C4, chess.D4, chess.E4, chess.F4,
    chess.C5, chess.D5, chess.E5, chess.F5,
    chess.C6, chess.D6, chess.E6, chess.F6,
}

METRIC_KEYS = [
    "Stockfish_Acc_%", "Opening_Acc_%", "Late_Game_Acc_%", "Endgame_Drift_%",
    "Blunder_Rate_%", "Inaccuracy_Rate_%", "Tilt_Contagion_%", "Def_Move_Acc_%",
    "Forcing_%", "Territory_%", "Central_Control_%", "KingZone_Moves",
    "Opp_Avg_Mobility", "Opp_Blunders_Induced", "Chaos_Index", "Pawn_Push_%",
    "Queen_Trade_Initiated", "Practical_Aggression", "Killer_Instinct_Flag", "Comeback_Flag",
]

# Accuracy-based metrics are zero-weighted for style matching while kept visible in tables.
METRIC_WEIGHTS = {
    "Stockfish_Acc_%": 0.0,
    "Opening_Acc_%": 0.0,
    "Late_Game_Acc_%": 0.0,
    "Endgame_Drift_%": 0.0,
    "Blunder_Rate_%": 0.0,
    "Inaccuracy_Rate_%": 0.0,
    "Tilt_Contagion_%": 0.0,
    "Def_Move_Acc_%": 0.0,
    "Forcing_%": 1.3,
    "Territory_%": 1.2,
    "Central_Control_%": 1.1,
    "KingZone_Moves": 1.4,
    "Opp_Avg_Mobility": 1.2,
    "Opp_Blunders_Induced": 1.0,
    "Chaos_Index": 1.3,
    "Pawn_Push_%": 1.0,
    "Queen_Trade_Initiated": 1.1,
    "Practical_Aggression": 1.4,
    "Killer_Instinct_Flag": 0.8,
    "Comeback_Flag": 0.8,
}

METRIC_RANK_BOUNDS_15 = {
    "Stockfish_Acc_%": (60.0, 96.0),
    "Opening_Acc_%": (60.0, 96.0),
    "Late_Game_Acc_%": (55.0, 95.0),
    "Endgame_Drift_%": (-10.0, 15.0),
    "Blunder_Rate_%": (0.0, 12.0),
    "Inaccuracy_Rate_%": (2.0, 22.0),
    "Tilt_Contagion_%": (0.0, 50.0),
    "Def_Move_Acc_%": (55.0, 95.0),
    "Forcing_%": (5.0, 45.0),
    "Territory_%": (15.0, 65.0),
    "Central_Control_%": (5.0, 35.0),
    "KingZone_Moves": (0.0, 12.0),
    "Opp_Avg_Mobility": (20.0, 42.0),
    "Opp_Blunders_Induced": (0.0, 5.0),
    "Chaos_Index": (2.0, 18.0),
    "Pawn_Push_%": (5.0, 35.0),
    "Queen_Trade_Initiated": (0.0, 1.0),
    "Practical_Aggression": (20.0, 95.0),
    "Killer_Instinct_Flag": (0.0, 1.0),
    "Comeback_Flag": (0.0, 1.0),
}

# Replace placeholder tuples with outputs from prime_tuples_15.txt as you finish each legend.
PLAYERS_15 = {
    "Adolf Anderssen": {
        "lane": "Romantic / Sacrificial",
        "style": "Classical Romantic Attacker",
        "profile": (80.0, 81.0, 77.0, 3.0, 5.5, 11.0, 15.0, 74.0, 28.0, 46.0, 18.0, 5.0, 28.5, 2.2, 11.5, 21.0, 0.2, 74.0, 0.8, 0.3),
    },
    "Paul Morphy": {
        "lane": "Romantic / Sacrificial",
        "style": "Rapid Development & Tactical Punisher",
        "profile": (84.0, 86.0, 81.0, 3.0, 3.8, 9.0, 10.0, 79.0, 30.0, 48.0, 22.0, 5.5, 26.5, 2.5, 10.8, 19.0, 0.2, 77.0, 0.9, 0.3),
    },
    "Mikhail Tal": {
        "lane": "Romantic / Sacrificial",
        "style": "Dynamic Sacrificial Magician",
        "profile": (83.0, 83.0, 80.0, 3.0, 4.5, 10.5, 12.0, 78.0, 33.0, 49.0, 20.0, 6.0, 26.0, 2.8, 13.5, 20.0, 0.2, 84.0, 0.9, 0.5),
    },
    "Garry Kasparov": {
        "lane": "Dynamic / Combinational",
        "style": "High-Energy Initiative & Preparation Monster",
        "profile": (89.0, 90.0, 87.0, 2.0, 2.2, 7.0, 7.0, 85.0, 31.0, 50.0, 24.0, 5.0, 26.8, 2.1, 10.2, 22.0, 0.3, 81.0, 0.9, 0.5),
    },
    "Alexander Alekhine": {
        "lane": "Dynamic / Combinational",
        "style": "Asymmetric Attack & Combination Weaver",
        "profile": (85.0, 86.0, 83.0, 2.5, 3.2, 8.5, 9.0, 81.0, 29.0, 47.0, 21.0, 4.8, 27.5, 2.3, 11.0, 20.0, 0.3, 76.0, 0.8, 0.4),
    },
    "Bobby Fischer": {
        "lane": "Dynamic / Combinational",
        "style": "Precision Initiative & Endgame Converter",
        "profile": (90.0, 91.0, 89.0, 1.5, 1.8, 6.2, 6.0, 87.0, 27.0, 46.0, 23.0, 4.2, 27.2, 2.0, 8.5, 18.0, 0.4, 72.0, 0.9, 0.4),
    },
    "Anatoly Karpov": {
        "lane": "Squeezers / Prophylactics",
        "style": "Boa Constrictor Positional Squeezer",
        "profile": (89.5, 90.0, 89.0, 0.5, 1.8, 6.5, 6.0, 87.5, 18.0, 41.0, 22.0, 2.2, 24.5, 1.8, 6.2, 16.0, 0.6, 56.0, 0.8, 0.4),
    },
    "Tigran Petrosian": {
        "lane": "Squeezers / Prophylactics",
        "style": "Prophylactic Fortress & Exchange Master",
        "profile": (88.0, 89.0, 88.0, 0.5, 1.9, 6.8, 5.5, 88.0, 15.0, 37.0, 19.0, 1.5, 24.0, 1.7, 5.5, 14.0, 0.7, 48.0, 0.7, 0.4),
    },
    "Aron Nimzowitsch": {
        "lane": "Squeezers / Prophylactics",
        "style": "Hypermodern Blockade & Restraint Architect",
        "profile": (83.5, 84.0, 82.0, 1.5, 3.5, 9.0, 9.0, 81.0, 19.0, 40.0, 20.0, 2.4, 25.0, 2.0, 7.8, 15.0, 0.5, 55.0, 0.7, 0.4),
    },
    "Jose Raul Capablanca": {
        "lane": "Endgame / Technicians",
        "style": "Effortless Clarity & Endgame Technician",
        "profile": (88.5, 89.5, 89.0, 0.5, 1.7, 6.2, 5.0, 87.0, 19.0, 41.0, 21.0, 2.0, 26.5, 1.8, 5.8, 16.0, 0.6, 54.0, 0.8, 0.3),
    },
    "Akiba Rubinstein": {
        "lane": "Endgame / Technicians",
        "style": "Deep Rook & Pawn Endgame Virtuoso",
        "profile": (87.0, 88.0, 88.0, 0.0, 2.1, 7.0, 7.0, 85.0, 18.0, 40.0, 20.0, 1.8, 26.0, 1.8, 6.0, 17.0, 0.6, 53.0, 0.7, 0.3),
    },
    "Magnus Carlsen": {
        "lane": "Endgame / Technicians",
        "style": "Relentless Grinding & Practical Endgame Master",
        "profile": (91.5, 91.0, 92.0, -1.0, 1.4, 5.5, 4.5, 90.0, 22.0, 44.0, 23.0, 3.0, 25.8, 2.1, 6.8, 19.0, 0.5, 64.0, 0.9, 0.6),
    },
    "Bent Larsen": {
        "lane": "Unorthodox / Pragmatists",
        "style": "Flank-Opening & Fighting Pragmatist",
        "profile": (84.0, 83.0, 82.0, 1.5, 3.6, 9.5, 10.0, 80.0, 25.0, 44.0, 19.0, 3.8, 27.5, 2.2, 9.6, 21.0, 0.4, 68.0, 0.8, 0.5),
    },
    "Emanuel Lasker": {
        "lane": "Unorthodox / Pragmatists",
        "style": "Psychological & Practical Survivor",
        "profile": (85.5, 85.0, 85.5, 0.0, 2.8, 8.0, 6.5, 85.0, 22.0, 42.0, 20.0, 3.0, 27.0, 2.3, 8.2, 18.0, 0.4, 63.0, 0.8, 0.6),
    },
    "Mikhail Botvinnik": {
        "lane": "Unorthodox / Pragmatists",
        "style": "Scientific & Structural Preparation Planner",
        "profile": (88.0, 89.0, 87.5, 1.5, 2.2, 7.0, 6.5, 85.5, 23.0, 44.0, 23.0, 3.4, 26.2, 2.0, 7.6, 20.0, 0.4, 66.0, 0.8, 0.4),
    },
}


def find_stockfish():
    candidates = [
        shutil.which("stockfish"),
        "/usr/games/stockfish",
        "/usr/bin/stockfish",
        r"C:\stockfish\stockfish-windows-x86-64-avx2.exe",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def cp_to_win_pct(score, color):
    pov = score.pov(color)
    if pov.is_mate():
        cp = 1000 if pov.mate() > 0 else -1000
    else:
        cp = max(-1000, min(1000, pov.score()))
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def win_drop_to_accuracy(drop):
    if drop <= 0:
        return 100.0
    acc = 103.1668 * math.exp(-0.04354 * drop) - 3.1669
    return max(0.0, min(100.0, acc))


def analyze_pgn_20_metrics(pgn_text, player_name, engine, sf_limit, max_games=50, time_filter="All"):
    rows = []
    stream = io.StringIO(pgn_text)
    target = (player_name or "").strip().lower()

    while len(rows) < max_games:
        game = chess.pgn.read_game(stream)
        if game is None:
            break
        if game.headers.get("Variant", "Standard").lower() != "standard":
            continue

        tc = game.headers.get("TimeControl", "").lower()
        if time_filter != "All":
            if time_filter == "Classical" and ("+" not in tc and tc.isdigit() and int(tc) < 1500):
                continue

        white = game.headers.get("White", "")
        black = game.headers.get("Black", "")
        w_low, b_low = white.lower(), black.lower()

        if target:
            if target in w_low:
                is_white = True
            elif target in b_low:
                is_white = False
            else:
                continue
        else:
            is_white = True

        my_color = chess.WHITE if is_white else chess.BLACK
        board = game.board()
        moves = list(game.mainline_moves())
        if len(moves) < 14:
            continue

        my_moves = forcing = territory = central = king_zone = pawn_pushes = 0
        blunders = inaccuracies = opp_blunders = initiated_queen_trade = 0
        queens_traded = was_winning = was_losing = False
        opp_mobilities, win_swings = [], []
        move_accs, opening_accs, late_accs, def_accs = [], [], [], []
        error_move_nums = []

        info = engine.analyse(board, sf_limit)
        prev_win_pct = cp_to_win_pct(info["score"], my_color)

        for move in moves:
            turn_color = board.turn
            is_capture = board.is_capture(move)
            moving_piece = board.piece_at(move.from_square)
            captured_piece = board.piece_at(move.to_square)
            board.push(move)

            info = engine.analyse(board, sf_limit)
            curr_win_pct = cp_to_win_pct(info["score"], my_color)
            win_swings.append(abs(curr_win_pct - prev_win_pct))

            if curr_win_pct >= 75:
                was_winning = True
            if curr_win_pct <= 25:
                was_losing = True

            if turn_color == my_color:
                my_moves += 1
                opp_mobilities.append(board.legal_moves.count())
                win_drop = prev_win_pct - curr_win_pct
                acc = win_drop_to_accuracy(win_drop)
                move_accs.append(acc)
                if my_moves <= 12:
                    opening_accs.append(acc)
                if my_moves >= 26:
                    late_accs.append(acc)
                if prev_win_pct < 35:
                    def_accs.append(acc)
                if win_drop >= 20:
                    blunders += 1
                elif win_drop >= 5:
                    inaccuracies += 1
                if win_drop >= 10:
                    error_move_nums.append(my_moves)
                if (
                    not queens_traded
                    and moving_piece and moving_piece.piece_type == chess.QUEEN
                    and captured_piece and captured_piece.piece_type == chess.QUEEN
                ):
                    queens_traded = True
                    if prev_win_pct < 65:
                        initiated_queen_trade = 1
                if is_capture or board.is_check():
                    forcing += 1
                to_rank = chess.square_rank(move.to_square)
                if (is_white and to_rank >= 4) or (not is_white and to_rank <= 3):
                    territory += 1
                if move.to_square in EXTENDED_CENTER:
                    central += 1
                if moving_piece and moving_piece.piece_type == chess.PAWN:
                    if (is_white and to_rank >= 3) or (not is_white and to_rank <= 4):
                        pawn_pushes += 1
                enemy_king = board.king(not my_color)
                if enemy_king is not None and chess.square_distance(move.to_square, enemy_king) <= 1:
                    king_zone += 1
            else:
                if (curr_win_pct - prev_win_pct) >= 20:
                    opp_blunders += 1

            prev_win_pct = curr_win_pct

        tilt_followups = sum(
            1 for i in range(1, len(error_move_nums)) if error_move_nums[i] - error_move_nums[i - 1] <= 3
        )
        tilt_pct = round((tilt_followups / len(error_move_nums)) * 100, 1) if len(error_move_nums) > 1 else 0.0
        sf_acc = sum(move_accs) / len(move_accs)
        open_acc = sum(opening_accs) / len(opening_accs) if opening_accs else sf_acc
        late_acc = sum(late_accs) / len(late_accs) if late_accs else sf_acc
        drift = sf_acc - late_acc
        def_acc = sum(def_accs) / len(def_accs) if def_accs else sf_acc
        forcing_pct = (forcing / my_moves) * 100
        territory_pct = (territory / my_moves) * 100
        center_pct = (central / my_moves) * 100
        avg_mob = sum(opp_mobilities) / len(opp_mobilities)
        chaos = sum(win_swings) / len(win_swings)
        pawn_push_pct = (pawn_pushes / my_moves) * 100
        squeeze_bonus = max(0.0, (32.0 - avg_mob) * 1.5)
        practical_aggr = min(100.0, (forcing_pct * 0.7) + (territory_pct * 0.6) + (king_zone * 2.0) + squeeze_bonus)

        rows.append({
            "Game": len(rows) + 1,
            "White": white,
            "Black": black,
            "Stockfish_Acc_%": round(sf_acc, 1),
            "Opening_Acc_%": round(open_acc, 1),
            "Late_Game_Acc_%": round(late_acc, 1),
            "Endgame_Drift_%": round(drift, 1),
            "Blunder_Rate_%": round((blunders / my_moves) * 100, 1),
            "Inaccuracy_Rate_%": round((inaccuracies / my_moves) * 100, 1),
            "Tilt_Contagion_%": tilt_pct,
            "Def_Move_Acc_%": round(def_acc, 1),
            "Forcing_%": round(forcing_pct, 1),
            "Territory_%": round(territory_pct, 1),
            "Central_Control_%": round(center_pct, 1),
            "KingZone_Moves": king_zone,
            "Opp_Avg_Mobility": round(avg_mob, 1),
            "Opp_Blunders_Induced": opp_blunders,
            "Chaos_Index": round(chaos, 1),
            "Pawn_Push_%": round(pawn_push_pct, 1),
            "Queen_Trade_Initiated": initiated_queen_trade,
            "Practical_Aggression": round(practical_aggr, 1),
            "Killer_Instinct_Flag": 1 if was_winning else 0,
            "Comeback_Flag": 1 if was_losing else 0,
        })
    return rows


def normalize_val(key, val):
    lo, hi = METRIC_RANK_BOUNDS_15.get(key, (0.0, 100.0))
    if hi == lo:
        return 0.5
    return max(0.0, min(1.0, (val - lo) / (hi - lo)))


def match_legends(user_means):
    scores = []
    for name, info in PLAYERS_15.items():
        prof = info["profile"]
        weighted_sq_diff = 0.0
        total_w = 0.0
        for idx, key in enumerate(METRIC_KEYS):
            w = METRIC_WEIGHTS.get(key, 0.0)
            if w <= 0.0:
                continue
            u_norm = normalize_val(key, float(user_means[key]))
            p_norm = normalize_val(key, float(prof[idx]))
            weighted_sq_diff += w * ((u_norm - p_norm) ** 2)
            total_w += w
        dist = math.sqrt(weighted_sq_diff / total_w) if total_w > 0 else 1.0
        similarity = max(0.0, min(100.0, (1.0 - dist) * 100.0))
        scores.append((name, info["lane"], info["style"], round(similarity, 1)))
    scores.sort(key=lambda x: x[3], reverse=True)
    return scores


def fetch_lichess_pgn(username, max_games=50):
    url = f"https://lichess.org/api/games/user/{username.strip()}"
    params = {"max": max_games, "perfType": "classical,rapid,blitz", "pgnInJson": "false"}
    resp = requests.get(url, params=params, headers={**HEADERS, "Accept": "application/x-chess-pgn"}, timeout=20)
    resp.raise_for_status()
    return resp.text


def fetch_chesscom_pgn(username, max_games=50):
    uname = username.strip().lower()
    archives_resp = requests.get(f"https://api.chess.com/pub/player/{uname}/games/archives", headers=HEADERS, timeout=15)
    archives_resp.raise_for_status()
    archives = archives_resp.json().get("archives", [])
    pgn_chunks = []
    games_found = 0
    for arch_url in reversed(archives):
        if games_found >= max_games:
            break
        g_resp = requests.get(arch_url, headers=HEADERS, timeout=15)
        if g_resp.status_code != 200:
            continue
        for g in reversed(g_resp.json().get("games", [])):
            if g.get("pgn") and g.get("rules") == "chess":
                pgn_chunks.append(g["pgn"])
                games_found += 1
                if games_found >= max_games:
                    break
    return "\n\n".join(pgn_chunks)


st.title("Moneyball Chess — 15 Player Styles")
st.caption("Style matching uses behavioral & tactical metrics (accuracy metrics are displayed for reference with 0.0 match weight).")

sf_path = find_stockfish()
with st.sidebar:
    st.header("Analysis Settings")
    source_mode = st.radio("Game Source", ["Upload / Paste PGN (OTB Games)", "Lichess", "Chess.com"])
    player_filter = st.text_input("Your Name in the PGN (optional)", value="")
    username_input = st.text_input("Lichess / Chess.com Username", value="") if source_mode != "Upload / Paste PGN (OTB Games)" else ""
    max_games = st.slider("Max Games to Analyze", min_value=5, max_value=50, value=20, step=5)
    sf_depth = st.slider("Stockfish Search Depth", min_value=6, max_value=14, value=9, step=1)
    time_filter = st.selectbox("Time Control Filter", ["All", "Classical"])
    custom_sf = st.text_input("Custom Stockfish Path (optional)", value=sf_path or "")

pgn_text = ""
target_name = player_filter

if source_mode == "Upload / Paste PGN (OTB Games)":
    uploaded = st.file_uploader("Upload .pgn file", type=["pgn"])
    pasted = st.text_area("Or paste PGN text", height=140)
    if uploaded is not None:
        pgn_text = uploaded.read().decode("utf-8", errors="replace")
    elif pasted.strip():
        pgn_text = pasted
else:
    target_name = username_input

if st.button("Analyze PGN & Match Style", type="primary"):
    engine_bin = custom_sf.strip() or sf_path
    if not engine_bin or not os.path.exists(engine_bin):
        st.error("Stockfish binary was not found. Install Stockfish or provide a valid path in the sidebar.")
    else:
        try:
            if source_mode == "Lichess":
                if not username_input.strip():
                    st.warning("Enter a Lichess username first.")
                    st.stop()
                pgn_text = fetch_lichess_pgn(username_input, max_games=max_games)
            elif source_mode == "Chess.com":
                if not username_input.strip():
                    st.warning("Enter a Chess.com username first.")
                    st.stop()
                pgn_text = fetch_chesscom_pgn(username_input, max_games=max_games)

            if not pgn_text.strip():
                st.warning("No PGN games available to analyze.")
                st.stop()

            engine = chess.engine.SimpleEngine.popen_uci(engine_bin)
            try:
                rows = analyze_pgn_20_metrics(
                    pgn_text=pgn_text,
                    player_name=target_name,
                    engine=engine,
                    sf_limit=chess.engine.Limit(depth=sf_depth, time=0.05),
                    max_games=max_games,
                    time_filter=time_filter,
                )
            finally:
                engine.quit()

            if not rows:
                st.warning("No matching standard games (14+ moves) found.")
            else:
                df = pd.DataFrame(rows)
                means = df[METRIC_KEYS].mean()
                matches = match_legends(means)

                top_name, top_lane, top_style, top_sim = matches[0]
                st.subheader(f"Top Style Match: {top_name} ({top_sim}%)")
                st.write(f"**Lane:** {top_lane} — **Archetype:** {top_style}")

                st.markdown("### Top Legend Matches")
                st.dataframe(pd.DataFrame(matches, columns=["Legend", "Lane", "Archetype", "Style Match %"]), use_container_width=True)

                st.markdown("### 20-Metric Profile Averages")
                st.dataframe(means.round(2).to_frame(name="Average"), use_container_width=True)

                st.markdown("### Per-Game Breakdown")
                st.dataframe(df, use_container_width=True)
        except Exception as exc:
            st.error(f"Analysis failed: {exc}")

