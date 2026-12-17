import math
import os
import shutil
from pathlib import Path
import chess
import chess.engine
import chess.pgn
import pandas as pd

DOWNLOADS_ROOT = Path(r"C:\Users\ollie\Downloads")
STOCKFISH_PATH = shutil.which("stockfish") or r"C:\stockfish\stockfish-windows-x86-64-avx2.exe"
OUTPUT_FILE = Path("prime_tuples_15.txt")
SAMPLE_SIZE = 200
SF_LIMIT = chess.engine.Limit(depth=10, time=0.05)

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

ROSTER_15 = [
    ("Adolf Anderssen", "Anderssen", ["anderssen"]),
    ("Paul Morphy", "Morphy", ["morphy"]),
    ("Mikhail Tal", "Tal", ["tal"]),
    ("Garry Kasparov", "Kasparov", ["kasparov"]),
    ("Alexander Alekhine", "Alekhine", ["alekhine"]),
    ("Bobby Fischer", "Fischer", ["fischer"]),
    ("Anatoly Karpov", "Karpov", ["karpov"]),
    ("Tigran Petrosian", "Petrosian", ["petrosian"]),
    ("Aron Nimzowitsch", "Nimzowitsch", ["nimzowitsch", "nimzovich"]),
    ("Jose Raul Capablanca", "Capablanca", ["capablanca"]),
    ("Akiba Rubinstein", "Rubinstein", ["rubinstein"]),
    ("Magnus Carlsen", "Carlsen", ["carlsen"]),
    ("Bent Larsen", "Larsen", ["larsen"]),
    ("Emanuel Lasker", "Lasker", ["lasker"]),
    ("Mikhail Botvinnik", "Botvinnik", ["botvinnik"]),
]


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


def find_pgn_in_folder(folder: Path) -> Path | None:
    if not folder.exists() or not folder.is_dir():
        return None
    pgns = sorted(folder.rglob("*.pgn"))
    return pgns[0] if pgns else None


def analyze_single_game(game, filters, engine, sf_limit):
    if game.headers.get("Variant", "Standard").lower() != "standard":
        return None

    white = game.headers.get("White", "")
    black = game.headers.get("Black", "")
    w_low, b_low = white.lower(), black.lower()

    if any(tok.lower() in w_low for tok in filters):
        is_white = True
    elif any(tok.lower() in b_low for tok in filters):
        is_white = False
    else:
        return None

    my_color = chess.WHITE if is_white else chess.BLACK
    board = game.board()
    moves = list(game.mainline_moves())
    if len(moves) < 14:
        return None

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

    return {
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
    }


def process_middle_slice(pgn_path: Path, filters: list[str], engine, sample_size=200):
    with open(pgn_path, encoding="utf-8", errors="replace") as f:
        offsets = list(chess.pgn.scan_offsets(f))

    total = len(offsets)
    if total == 0:
        return None, 0

    half = sample_size // 2
    start_idx = max(0, (total // 2) - half)
    end_idx = min(total, start_idx + sample_size)
    selected_offsets = offsets[start_idx:end_idx]

    rows = []
    with open(pgn_path, encoding="utf-8", errors="replace") as f:
        for offset in selected_offsets:
            f.seek(offset)
            game = chess.pgn.read_game(f)
            if game is None:
                continue
            rec = analyze_single_game(game, filters, engine, SF_LIMIT)
            if rec is not None:
                rows.append(rec)

    if not rows:
        return None, total

    means = pd.DataFrame(rows)[METRIC_KEYS].mean().round(2)
    tup = tuple(float(means[k]) for k in METRIC_KEYS)
    return tup, total


def main():
    if not STOCKFISH_PATH or not os.path.exists(STOCKFISH_PATH):
        print(f"Stockfish not found at: {STOCKFISH_PATH}")
        return

    engine = chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH)
    engine.configure({"Threads": 2})
    try:
        for idx, (legend_name, folder_name, filters) in enumerate(ROSTER_15, start=1):
            pgn_path = find_pgn_in_folder(DOWNLOADS_ROOT / folder_name)
            if not pgn_path:
                print(f"[{idx}/15] [SKIP] {legend_name}: no .pgn found in {DOWNLOADS_ROOT / folder_name}")
                continue
            print(f"[{idx}/15] Analyzing {legend_name} ({pgn_path.name})...")
            tup, total_games = process_middle_slice(pgn_path, filters, engine, SAMPLE_SIZE)
            if tup is None:
                print(f"[{idx}/15] [WARN] {legend_name}: no valid games analyzed in {pgn_path}")
                continue
            block = f"# {legend_name} (middle up to {SAMPLE_SIZE} of {total_games} games in {pgn_path.name})\n{tup},\n\n"
            print(block)
            with open(OUTPUT_FILE, "a", encoding="utf-8") as out:
                out.write(block)
    finally:
        engine.quit()


if __name__ == "__main__":
    main()

