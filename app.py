import io
import math
import os
import re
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

METRIC_DICTIONARY = {
    "Stockfish_Acc_%": "Average move accuracy (0-100%) using Lichess Win% conversion. Shown for reference; excluded from style matching.",
    "Opening_Acc_%": "Move accuracy across Moves 1-12. Shown for reference; excluded from style matching.",
    "Late_Game_Acc_%": "Move accuracy from Move 26 onward. Shown for reference; excluded from style matching.",
    "Endgame_Drift_%": "Overall Stockfish_Acc_% minus Late_Game_Acc_% (positive = fading on move 26+). Shown for reference; excluded from style matching.",
    "Blunder_Rate_%": "% of your moves dropping Win% by 20+ percentage points.",
    "Inaccuracy_Rate_%": "% of your moves dropping Win% by 5 to 19.9 percentage points.",
    "Tilt_Contagion_%": "% of errors (Win% drop >=10%) followed by another error within 3 moves.",
    "Def_Move_Acc_%": "Accuracy on moves when your Win% is under 35%. Shown for reference; excluded from style matching.",
    "Forcing_%": "% of your moves that are checks or captures.",
    "Territory_%": "% of your moves landing on the opponent's half of the board.",
    "Central_Control_%": "% of your moves landing in c3-f6.",
    "KingZone_Moves": "Moves landing on or adjacent to the enemy king.",
    "Opp_Avg_Mobility": "Average legal moves available to your opponent per turn (lower = tighter squeeze).",
    "Opp_Blunders_Induced": "Opponent blunders (Win% swing >=20% in your favor) right after your move.",
    "Chaos_Index": "Average Win% swing per move across the game.",
    "Pawn_Push_%": "% of your moves pushing a pawn onto rank 4+ (White) or 5- (Black).",
    "Queen_Trade_Initiated": "1 if you initiated the queen trade when Win% < 65%, else 0.",
    "Practical_Aggression": "0-100 score combining Forcing %, Territory %, KingZone_Moves, and Mobility Squeeze.",
    "Killer_Instinct_Flag": "1 if you reached >=75% Win% at any point in the game, else 0.",
    "Comeback_Flag": "1 if you dropped to <=25% Win% at any point in the game, else 0.",
}

# 1-15 per-category rank bounds for the 15-legend roster
METRIC_RANK_BOUNDS_15 = {
    "Stockfish_Acc_%": (83.0, 93.0),
    "Opening_Acc_%": (84.0, 93.0),
    "Late_Game_Acc_%": (80.0, 93.0),
    "Endgame_Drift_%": (-1.0, 3.5),
    "Blunder_Rate_%": (1.5, 4.8),
    "Inaccuracy_Rate_%": (7.0, 14.0),
    "Tilt_Contagion_%": (10.0, 28.0),
    "Def_Move_Acc_%": (75.0, 92.5),
    "Forcing_%": (22.0, 38.0),
    "Territory_%": (27.0, 41.0),
    "Central_Control_%": (35.0, 45.5),
    "KingZone_Moves": (0.5, 2.0),
    "Opp_Avg_Mobility": (24.5, 29.0),
    "Opp_Blunders_Induced": (1.8, 3.6),
    "Chaos_Index": (4.2, 11.0),
    "Pawn_Push_%": (18.0, 27.0),
    "Queen_Trade_Initiated": (0.10, 0.45),
    "Practical_Aggression": (42.0, 66.0),
    "Killer_Instinct_Flag": (0.65, 0.90),
    "Comeback_Flag": (0.20, 0.40),
}

# Accuracy metrics (indices 0, 1, 2, 3, 7 — including Endgame_Drift_%) are weighted 0.0
# so they stay listed in tables/exports without affecting playstyle matching
METRIC_WEIGHTS = [
    0.0, 0.0, 0.0, 0.0, # Stockfish_Acc, Opening_Acc, Late_Game_Acc, Endgame_Drift (excluded)
    0.20, 0.15, 0.15, 0.0, # Blunder, Inaccuracy, Tilt, Def_Move_Acc (excluded)
    3.50, 3.50, 1.50, 3.80, # Forcing_%, Territory_%, Central_Control_%, KingZone_Moves
    3.20, 1.40, 3.80, 1.50, # Opp_Avg_Mobility, Opp_Blunders_Induced, Chaos_Index, Pawn_Push_%
    2.20, 4.00, 0.40, 0.40, # Queen_Trade_Initiated, Practical_Aggression, Killer_Instinct, Comeback
]

# 15 legends across 5 lanes:
# 1. Romantic & Sacrificial Attackers: Adolf Anderssen, Paul Morphy, Mikhail Tal
# 2. Dynamic & Combinational Powerhouses: Garry Kasparov, Alexander Alekhine, Bobby Fischer
# 3. Squeezers & Prophylactics: Anatoly Karpov, Tigran Petrosian, Aron Nimzowitsch
# 4. Endgame Grinders & Technicians: Jose Raul Capablanca, Akiba Rubinstein, Magnus Carlsen
# 5. Unorthodox Rebels & Pragmatists: Bent Larsen, Emanuel Lasker, Mikhail Botvinnik
PLAYERS_15 = [
    # Romantic & Sacrificial Attackers
    ("Adolf Anderssen", "Romantic Gambit & Attacking Legend", "Romantic & Sacrificial Attackers", (84.5, 86.0, 82.0, 2.5, 4.4, 13.5, 25.0, 76.0, 36.0, 38.0, 44.0, 1.8, 28.0, 3.3, 10.0, 25.0, 0.1, 61.5, 0.85, 0.30), "Adolf Anderssen was a German chess master and leading figure of the Romantic era, winning major tournaments in London (1851) and Baden-Baden (1870). He produced immortal attacking games full of daring sacrifices.", "King's Gambit", "Classical 1...e5", "Dutch Defense"),
    ("Paul Morphy", "Rapid Development & King Attacker", "Romantic & Sacrificial Attackers", (87.5, 89.0, 85.0, 2.5, 3.4, 11.5, 20.0, 80.0, 35.5, 37.5, 45.0, 1.8, 27.0, 3.2, 9.4, 24.0, 0.1, 60.0, 0.90, 0.20), "Paul Morphy was an American nineteenth-century prodigy widely considered the unofficial world champion of his era. His rapid piece development, open lines, and decisive attacking combinations defeated the strongest players of his day.", "Evans Gambit", "Two Knights Defense", "Queen's Gambit Declined"),
    ("Mikhail Tal", "Sacrificial King-Hunt Attacker", "Romantic & Sacrificial Attackers", (85.0, 86.0, 83.0, 2.0, 4.2, 13.0, 26.0, 76.0, 36.5, 38.5, 44.0, 1.9, 28.0, 3.4, 10.5, 26.0, 0.1, 64.0, 0.85, 0.35), "Mikhail Tal was the eighth World Chess Champion and one of the fiercest attacking players in history. Famous for dazzling sacrifices and wild initiative, he captured the world title in 1960 and won six Soviet Championships.", "Danish Gambit", "Sicilian Defense", "King's Indian Defense"),
    # Dynamic & Combinational Powerhouses
    ("Garry Kasparov", "High-Energy Dynamic Champion", "Dynamic & Combinational Powerhouses", (91.0, 91.5, 90.0, 1.0, 2.3, 9.0, 14.0, 88.0, 34.0, 42.0, 42.0, 1.5, 26.5, 2.4, 9.2, 24.0, 0.2, 62.0, 0.85, 0.25), "Garry Kasparov was the thirteenth World Chess Champion and a dominant force at world number one for two decades. He won the title in 1985 and achieved a peak rating of 2851.", "Scotch Game", "Sicilian Dragon", "King's Indian Defense"),
    ("Alexander Alekhine", "Relentless Combination & Attack Master", "Dynamic & Combinational Powerhouses", (88.5, 89.5, 87.0, 1.5, 3.0, 10.5, 18.0, 84.0, 35.0, 38.0, 44.0, 1.7, 27.5, 3.0, 9.2, 25.0, 0.2, 59.0, 0.85, 0.30), "Alexander Alekhine was the fourth World Chess Champion, winning the title from Jose Raul Capablanca in 1927. Celebrated for deep attacking combinations and relentless initiative, he held the crown until 1946.", "Vienna Game", "Alekhine's Defense", "King's Indian Defense"),
    ("Bobby Fischer", "Crisp, Precision Tactical Striker", "Dynamic & Combinational Powerhouses", (92.5, 92.5, 92.0, 0.5, 1.6, 7.0, 11.5, 89.5, 34.0, 38.0, 41.5, 1.6, 26.5, 2.4, 8.4, 23.0, 0.2, 58.5, 0.85, 0.20), "Bobby Fischer was the eleventh World Chess Champion, winning the title in 1972 against Boris Spassky. Known for razor-sharp preparation, crystal-clear tactics, and a famous 20-game winning streak in 1970-1971.", "Italian Game", "Sicilian Najdorf", "King's Indian Defense"),
    # Squeezers & Prophylactics
    ("Anatoly Karpov", "Boa-Constrictor Precision Grinder", "Squeezers & Prophylactics", (91.0, 90.5, 91.5, -0.5, 1.8, 8.0, 12.0, 90.0, 24.0, 30.5, 38.0, 0.6, 26.5, 2.0, 4.8, 20.0, 0.4, 45.5, 0.75, 0.25), "Anatoly Karpov was the twelfth World Chess Champion and one of the most dominant tournament players in chess history. He held the undisputed world crown from 1975 to 1985 and won over 160 first-place tournament finishes.", "Queen's Gambit", "Caro-Kann Defense", "Queen's Gambit Declined"),
    ("Tigran Petrosian", "Iron Squeeze & Prophylaxis Master", "Squeezers & Prophylactics", (89.5, 90.0, 89.0, 0.5, 2.2, 8.5, 14.0, 91.0, 22.0, 28.0, 35.0, 0.5, 24.5, 1.8, 4.2, 18.0, 0.4, 42.0, 0.65, 0.35), "Tigran Petrosian was the ninth World Chess Champion, earning the nickname 'Iron Tigran' for his near-impenetrable defensive skill and positional restraint. He held the title from 1963 to 1969 and won four Soviet Championships.", "Colle System", "Caro-Kann Defense", "Queen's Indian Defense"),
    ("Aron Nimzowitsch", "Hypermodern Blockade & Restraint Pioneer", "Squeezers & Prophylactics", (87.5, 88.0, 87.5, 0.0, 2.8, 10.5, 17.0, 88.5, 24.0, 29.0, 37.0, 0.5, 25.0, 2.2, 4.8, 18.0, 0.3, 44.5, 0.70, 0.30), "Aron Nimzowitsch was a leading hypermodern grandmaster and author of 'My System.' He popularized blockading pawns, controlling key squares from afar, and creating structural tension.", "Nimzo-Larsen Attack (1.b3)", "French Defense", "Nimzo-Indian Defense"),
    # Endgame Grinders & Technicians
    ("Jose Raul Capablanca", "Effortless Endgame & Clarity Master", "Endgame Grinders & Technicians", (91.5, 91.0, 92.0, -0.5, 1.7, 7.5, 11.0, 91.0, 24.0, 29.5, 37.0, 0.5, 27.0, 1.9, 4.5, 19.0, 0.4, 44.5, 0.75, 0.20), "Jose Raul Capablanca was the third World Chess Champion, famed for his crystal-clear positional intuition and endgame mastery. He held the world title from 1921 to 1927 and went eight years without losing a classical tournament game.", "Four Knights Game", "Classical 1...e5", "Queen's Gambit Declined"),
    ("Akiba Rubinstein", "Endgame & Structural Squeezing Specialist", "Endgame Grinders & Technicians", (90.5, 90.0, 91.5, -1.0, 1.9, 8.0, 12.0, 90.5, 24.5, 30.0, 37.5, 0.6, 26.0, 1.9, 4.6, 19.5, 0.4, 45.0, 0.75, 0.25), "Akiba Rubinstein was one of the strongest players of the early twentieth century and a widely feared endgame technician. He won a string of elite tournaments before World War I with patient structural play and precision in rook and pawn endings.", "Queen's Gambit", "Caro-Kann Defense", "Queen's Gambit Declined"),
    ("Magnus Carlsen", "Relentless Practical & Endgame Machine", "Endgame Grinders & Technicians", (92.5, 92.0, 93.0, -0.5, 1.5, 7.0, 10.0, 92.0, 27.0, 32.0, 39.0, 0.8, 26.0, 2.3, 5.4, 21.0, 0.3, 49.0, 0.80, 0.30), "Magnus Carlsen is a five-time World Chess Champion and widely regarded as one of the greatest players of all time. He held the classical world title from 2013 to 2023 and reached a peak rating of 2882.", "Reti Opening (1.Nf3)", "Caro-Kann Defense", "Queen's Gambit Declined"),
    # Unorthodox Rebels & Pragmatists
    ("Bent Larsen", "Unorthodox & Provocative Fighter", "Unorthodox Rebels & Pragmatists", (87.5, 88.0, 86.5, 1.0, 3.3, 11.5, 20.0, 85.0, 34.0, 36.5, 40.0, 1.4, 28.5, 2.6, 8.2, 23.0, 0.2, 55.0, 0.80, 0.35), "Bent Larsen was Denmark's greatest chess player and a major challenger in the 1960s and 1970s. He won numerous elite tournaments by steering games into unbalanced, unconventional territory.", "Larsen's Opening (1.b3)", "Scandinavian Defense", "Dutch Defense"),
    ("Emanuel Lasker", "Psychological & Practical Survivor", "Unorthodox Rebels & Pragmatists", (89.0, 88.0, 90.0, -1.0, 2.4, 9.5, 13.0, 91.5, 26.0, 31.5, 38.0, 0.8, 28.0, 2.5, 6.2, 21.0, 0.3, 48.0, 0.75, 0.40), "Emanuel Lasker held the World Chess Championship for a record 27 years from 1894 to 1921. Renowned for psychological resilience and finding tricky practical resources in difficult positions, he outlasted generations of top challengers.", "London System", "French Defense", "Queen's Gambit Declined"),
    ("Mikhail Botvinnik", "Scientific & Prepared Strategist", "Unorthodox Rebels & Pragmatists", (90.0, 90.5, 89.5, 0.5, 2.1, 8.5, 14.0, 88.0, 26.0, 31.0, 39.0, 0.8, 26.5, 2.0, 5.2, 21.0, 0.3, 47.0, 0.75, 0.25), "Mikhail Botvinnik was the sixth World Chess Champion and a foundational figure of the Soviet chess school. He won the world title three times between 1948 and 1963 and treated preparation and analysis like a science.", "English Opening (1.c4)", "French Defense", "Slav Defense"),
]


def value_to_rank_15(val, metric_key):
    lo, hi = METRIC_RANK_BOUNDS_15[metric_key]
    if hi <= lo:
        return 8.0
    ratio = (float(val) - lo) / (hi - lo)
    clamped = max(0.0, min(1.0, ratio))
    return 1.0 + clamped * 14.0


def vector_to_ranks_15(vec):
    return [value_to_rank_15(val, key) for val, key in zip(vec, METRIC_KEYS)]


LEGEND_RANK_PROFILES_15 = [
    (p[0], p[1], p[2], vector_to_ranks_15(p[3]), p[4], p[5], p[6], p[7])
    for p in PLAYERS_15
]


def find_stockfish():
    for candidate in ["/usr/games/stockfish", "/usr/bin/stockfish", shutil.which("stockfish")]:
        if candidate and os.path.exists(candidate):
            return candidate
    return shutil.which("stockfish")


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


def classify_time_control(headers):
    event = (headers.get("Event") or "").lower()
    tc = (headers.get("TimeControl") or "").strip()

    for fmt in ["bullet", "blitz", "rapid", "classical"]:
        if fmt in event:
            return fmt.capitalize()

    if tc and tc != "-":
        m = re.match(r"^(\d+)(?:\+(\d+))?$", tc)
        if m:
            base = int(m.group(1))
            inc = int(m.group(2) or 0)
            est = base + (40 * inc)
            if est < 180:
                return "Bullet"
            elif est < 480:
                return "Blitz"
            elif est < 1500:
                return "Rapid"
            else:
                return "Classical"

    return "Unknown"


def fetch_lichess_pgn(username, max_games, time_format):
    params = [f"max={max_games * 3}", "pgnInJson=false", "clocks=false", "evals=false"]
    if time_format != "All":
        params.append(f"perfType={time_format.lower()}")
    url = f"https://lichess.org/api/games/user/{username.strip()}?{'&'.join(params)}"
    resp = requests.get(url, headers=HEADERS, timeout=25)
    resp.raise_for_status()
    return resp.text


def fetch_chesscom_pgn(username, max_games, time_format):
    u = username.strip().lower()
    arch_resp = requests.get(f"https://api.chess.com/pub/player/{u}/games/archives", headers=HEADERS, timeout=25)
    arch_resp.raise_for_status()
    archives = arch_resp.json().get("archives", [])
    collected = []

    for archive_url in reversed(archives):
        g_resp = requests.get(archive_url, headers=HEADERS, timeout=25)
        if g_resp.status_code != 200:
            continue
        for g in reversed(g_resp.json().get("games", [])):
            if g.get("rules") != "chess":
                continue
            pgn_str = g.get("pgn", "")
            if not pgn_str:
                continue
            fmt = (g.get("time_class") or "").capitalize()
            if time_format != "All" and fmt.lower() != time_format.lower():
                continue
            collected.append(pgn_str)
            if len(collected) >= max_games:
                break
        if len(collected) >= max_games:
            break

    return "\n\n".join(collected)


def analyze_pgn_20_metrics(pgn_text, player_name, engine, sf_limit, max_games=10, time_filter="All"):
    pgn_io = io.StringIO(pgn_text)
    rows = []
    target = (player_name or "").strip().lower()

    while len(rows) < max_games:
        try:
            game = chess.pgn.read_game(pgn_io)
        except Exception:
            continue
        if game is None:
            break
        if game.headers.get("Variant", "Standard").lower() != "standard":
            continue

        time_fmt = classify_time_control(game.headers)
        if time_filter != "All" and time_fmt.lower() != time_filter.lower():
            continue

        white = game.headers.get("White", "")
        black = game.headers.get("Black", "")
        result = game.headers.get("Result", "")
        eco = game.headers.get("ECO", "Unknown")
        event = game.headers.get("Event", "Game")

        if target:
            if target in white.lower():
                is_white = True
            elif target in black.lower():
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

        if (is_white and result == "1-0") or (not is_white and result == "0-1"):
            outcome = "Win"
        elif result == "1/2-1/2":
            outcome = "Draw"
        else:
            outcome = "Loss"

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
            "Event": event,
            "Time_Format": time_fmt,
            "ECO": eco,
            "Color": "White" if is_white else "Black",
            "Opponent": black if is_white else white,
            "Outcome": outcome,
            "My_Moves": my_moves,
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


def match_single_player_20_metrics(df):
    user_raw_vec = [df[col].mean() for col in METRIC_KEYS]
    user_ranks = vector_to_ranks_15(user_raw_vec)

    user_aggr_rank = (
        user_ranks[8] + user_ranks[9] + user_ranks[11] + user_ranks[14] + user_ranks[17]
    ) / 5.0

    blunder = df["Blunder_Rate_%"].mean()
    tilt = df["Tilt_Contagion_%"].mean()
    drift = df["Endgame_Drift_%"].mean()
    mob = df["Opp_Avg_Mobility"].mean()

    max_l1 = sum(14.0 * w for w in METRIC_WEIGHTS)

    best = None
    for name, tag, lane, legend_ranks, bio, w_op, b_e4, b_d4 in LEGEND_RANK_PROFILES_15:
        legend_aggr_rank = (
            legend_ranks[8] + legend_ranks[9] + legend_ranks[11] + legend_ranks[14] + legend_ranks[17]
        ) / 5.0

        l1_dist = (
            sum(abs(u_r - l_r) * w for u_r, l_r, w in zip(user_ranks, legend_ranks, METRIC_WEIGHTS))
            + abs(user_aggr_rank - legend_aggr_rank) * 5.0
        )
        sim = max(5.0, min(99.5, round(100.0 * (1.0 - (l1_dist / (max_l1 * 0.75 + 40.0))), 1)))
        candidate = {
            "Player": name,
            "Style_Tag": tag,
            "Lane": lane,
            "Match_%": sim,
            "Endgame_Drift_%": round(drift, 1),
            "Bio": bio,
            "White_Opening": w_op,
            "Black_vs_e4": b_e4,
            "Black_vs_d4": b_d4,
        }
        if best is None or candidate["Match_%"] > best["Match_%"]:
            best = candidate

    if tilt >= 30.0:
        best_fix = (
            f"Break Tilt Contagion ({tilt:.1f}%): after any error dropping Win% by 10+ points, "
            "pause and play a calm, non-forcing stabilizing move instead of chasing immediate tactics."
        )
    elif drift >= 6.0:
        best_fix = (
            f"Stop Move 26+ Endgame Drift (+{drift:.1f}% accuracy drop): pace your clock earlier and favor "
            "clear, practical plans before fatigue or time trouble sets in."
        )
    elif mob >= 30.5:
        best_fix = (
            f"Restrict Opponent Mobility (avg {mob:.1f} legal moves): claim key central/outpost squares "
            "and limit your opponent's active replies."
        )
    else:
        best_fix = (
            f"Trim High-Impact Blunders ({blunder:.1f}%): do a quick one-move check on undefended pieces, "
            "checks, and king-zone threats before committing."
        )

    return best, best_fix


if "username_input" not in st.session_state:
    st.session_state["username_input"] = ""

st.title("Moneyball Chess — Single-Player Style Matcher")
st.caption("20 Moneyball metrics across 5, 10, 20, or 50 games—accuracy & Endgame Drift shown for reference, excluded from playstyle matching on a 1–15 roster.")

source_mode = st.radio(
    "Game Source",
    ["Online Account (Lichess / Chess.com)", "Upload / Paste PGN (OTB Games)"],
    horizontal=True,
)

pgn_payload = ""
player_label = ""
selected_time_fmt = "All"
game_count = 10

if source_mode == "Online Account (Lichess / Chess.com)":
    c1, c2, c3 = st.columns(3)
    with c1:
        platform = st.selectbox("Platform", ["Lichess", "Chess.com"])
    with c2:
        selected_time_fmt = st.selectbox("Time Format", ["All", "Bullet", "Blitz", "Rapid", "Classical"])
    with c3:
        game_count = st.selectbox("Games to Analyze", [5, 10, 20, 50], index=1)

    username = st.text_input("Username", key="username_input", placeholder="Enter Lichess or Chess.com username")

    q1, q2, q3 = st.columns([1, 1, 2])
    with q1:
        if st.button("Quick-Fill Lichess"):
            st.session_state["username_input"] = "olliediaps"
            st.rerun()
    with q2:
        if st.button("Quick-Fill Chess.com"):
            st.session_state["username_input"] = "rezzz0101"
            st.rerun()
    with q3:
        if st.button("Clear"):
            st.session_state["username_input"] = ""
            st.rerun()

    player_label = st.session_state["username_input"].strip()

    if st.button("Fetch & Match Style", type="primary"):
        if not player_label:
            st.warning("Please enter a username first.")
        else:
            with st.spinner(f"Fetching up to {game_count} {selected_time_fmt} games from {platform}..."):
                try:
                    if platform == "Lichess":
                        pgn_payload = fetch_lichess_pgn(player_label, game_count, selected_time_fmt)
                    else:
                        pgn_payload = fetch_chesscom_pgn(player_label, game_count, selected_time_fmt)
                except Exception as e:
                    st.error(f"Could not fetch games: {e}")
else:
    c1, c2 = st.columns(2)
    with c1:
        player_label = st.text_input("Your Name in the PGN (optional)", value="")
    with c2:
        selected_time_fmt = st.selectbox("Filter by Time Format", ["All", "Bullet", "Blitz", "Rapid", "Classical"])

    uploaded = st.file_uploader("Upload .pgn file", type=["pgn", "txt"])
    pasted = st.text_area("Or paste PGN text here", height=150)

    if st.button("Analyze PGN & Match Style", type="primary"):
        if uploaded is not None:
            pgn_payload = uploaded.read().decode("utf-8", errors="ignore")
        elif pasted.strip():
            pgn_payload = pasted
        else:
            st.warning("Please upload a .pgn file or paste PGN text first.")

sf_depth = st.slider("Stockfish Search Depth", min_value=8, max_value=14, value=11)

if pgn_payload:
    sf_path = find_stockfish()
    if not sf_path:
        st.error("Stockfish engine not found in the runtime environment.")
    else:
        limit_count = game_count if source_mode == "Online Account (Lichess / Chess.com)" else 50
        with st.spinner(f"Analyzing games across all 20 metrics at depth {sf_depth}..."):
            engine = chess.engine.SimpleEngine.popen_uci(sf_path)
            engine.configure({"Threads": 2})
            try:
                rows = analyze_pgn_20_metrics(
                    pgn_payload,
                    player_label,
                    engine,
                    chess.engine.Limit(depth=sf_depth, time=0.06),
                    max_games=limit_count,
                    time_filter=selected_time_fmt,
                )
            finally:
                engine.quit()

        if not rows:
            st.warning("No matching standard games found.")
        else:
            df = pd.DataFrame(rows)
            one_match, best_fix = match_single_player_20_metrics(df)

            st.info(
                f"**Overall Style Match: {one_match['Player']} ({one_match['Match_%']}%)**\n\n"
                f"**Playing Style:** {one_match['Style_Tag']} ({one_match['Lane']})\n\n"
                f"**Avg Endgame Drift (reference only):** {one_match['Endgame_Drift_%']:+.1f}%"
            )
            st.success(
                f"**Player Profile & Achievements:** {one_match['Bio']}\n\n"
                f"**Recommended Club Openings:**\n"
                f"- **As White:** {one_match['White_Opening']}\n"
                f"- **Black vs. 1.e4:** {one_match['Black_vs_e4']}\n"
                f"- **Black vs. 1.d4:** {one_match['Black_vs_d4']}"
            )
            st.warning(f"**Best Fix to Help Your Game:** {best_fix}")

            st.subheader("20-Metric Averages Across Analyzed Games")
            st.caption("Accuracy and Endgame_Drift_% columns remain displayed here and in exports, but carry 0.0 weight in playstyle matching.")
            st.dataframe(df[METRIC_KEYS].mean().round(2).to_frame(name="Average").T, width="stretch")

            st.subheader(f"Per-Game Breakdown ({len(df)} games)")
            st.dataframe(df, width="stretch")

            st.download_button("Download CSV", df.to_csv(index=False), "moneyball_20_match.csv", "text/csv")

with st.expander("1–15 Per-Category Ranks Across All 15 Players"):
    ranks_rows = []
    for p_name, _, p_lane, p_ranks, *_ in LEGEND_RANK_PROFILES_15:
        row = {"Player": p_name, "Lane": p_lane}
        for key, r_val in zip(METRIC_KEYS, p_ranks):
            row[key] = round(r_val, 1)
        ranks_rows.append(row)
    st.dataframe(pd.DataFrame(ranks_rows), width="stretch")

with st.expander("Browse All 15 Players & Their Recommended Openings"):
    roster_df = pd.DataFrame([
        {
            "#": idx + 1,
            "Player": p[0],
            "Lane": p[2],
            "Playing Style": p[1],
            "White": p[5],
            "Black vs. e4": p[6],
            "Black vs. d4": p[7],
            "Two-Sentence Bio & Achievements": p[4],
        }
        for idx, p in enumerate(PLAYERS_15)
    ])
    st.dataframe(roster_df, width="stretch")

with st.expander("Metric Dictionary (All 20 Metrics)"):
    for k, v in METRIC_DICTIONARY.items():
        st.markdown(f"- **{k}:** {v}")

