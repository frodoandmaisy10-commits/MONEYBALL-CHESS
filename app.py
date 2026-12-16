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

st.set_page_config(page_title="Moneyball Chess — 50 Player Styles", layout="wide")

HEADERS = {"User-Agent": "MoneyballChess/7.3"}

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
    "Stockfish_Acc_%": "Average move accuracy (0-100%) using Lichess Win% conversion.",
    "Opening_Acc_%": "Move accuracy across Moves 1-12.",
    "Late_Game_Acc_%": "Move accuracy from Move 26 onward.",
    "Endgame_Drift_%": "Overall accuracy minus Late_Game_Acc_% (positive = fading late).",
    "Blunder_Rate_%": "% of your moves dropping Win% by 20+ percentage points.",
    "Inaccuracy_Rate_%": "% of your moves dropping Win% by 5 to 19.9 percentage points.",
    "Tilt_Contagion_%": "% of errors (Win% drop >=10%) followed by another error within 3 moves.",
    "Def_Move_Acc_%": "Accuracy on moves when your Win% is under 35%.",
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

# Wide bounds so aggressive/chaotic/king-zone highs and defensive/low-chaos lows don't clip to 1 or 50
METRIC_RANK_BOUNDS = {
    "Stockfish_Acc_%": (72.0, 94.0),
    "Opening_Acc_%": (74.0, 95.0),
    "Late_Game_Acc_%": (68.0, 94.0),
    "Endgame_Drift_%": (-4.0, 12.0),
    "Blunder_Rate_%": (1.0, 9.0),
    "Inaccuracy_Rate_%": (5.0, 22.0),
    "Tilt_Contagion_%": (0.0, 42.0),
    "Def_Move_Acc_%": (65.0, 94.0),
    "Forcing_%": (15.0, 48.0),
    "Territory_%": (22.0, 56.0),
    "Central_Control_%": (28.0, 52.0),
    "KingZone_Moves": (0.5, 8.0),
    "Opp_Avg_Mobility": (22.0, 34.0),
    "Opp_Blunders_Induced": (0.5, 4.0),
    "Chaos_Index": (3.0, 15.0),
    "Pawn_Push_%": (14.0, 30.0),
    "Queen_Trade_Initiated": (0.0, 0.5),
    "Practical_Aggression": (35.0, 82.0),
    "Killer_Instinct_Flag": (0.2, 1.0),
    "Comeback_Flag": (0.1, 0.8),
}

# Heavy emphasis on playing-style traits so attackers vs. defenders vs. grinders separate cleanly
METRIC_WEIGHTS = [
    0.35, 0.25, 0.35, 0.25, # Stockfish_Acc, Opening_Acc, Late_Game_Acc, Endgame_Drift
    0.25, 0.25, 0.20, 0.70, # Blunder, Inaccuracy, Tilt, Def_Move_Acc
    3.00, 3.00, 1.40, 3.20, # Forcing_%, Territory_%, Central_Control_%, KingZone_Moves
    2.40, 1.40, 3.20, 1.60, # Opp_Avg_Mobility, Opp_Blunders_Induced, Chaos_Index, Pawn_Push_%
    2.20, 3.50, 0.50, 0.50, # Queen_Trade_Initiated, Practical_Aggression, Killer_Instinct, Comeback
]

# Tuple: (name, style_tag, lane, targets_20, bio, white_opening, black_vs_e4, black_vs_d4)
PLAYERS_50 = [
    ("Garry Kasparov", "High-Energy Dynamic Champion", "dynamic", (91.0, 91.5, 90.0, 1.0, 2.3, 9.0, 14.0, 88.0, 34.0, 46.0, 42.0, 4.5, 26.5, 2.2, 11.5, 24.0, 0.2, 72.0, 0.85, 0.25), "Garry Kasparov was the thirteenth World Chess Champion and a dominant force at world number one for two decades. He won the title in 1985, defended it across fierce rivalry matches, and achieved a peak rating of 2851.", "Scotch Game", "Sicilian Dragon", "King's Indian Defense"),
    ("Mikhail Tal", "Sacrificial King-Hunt Attacker", "attacker", (85.0, 86.0, 83.0, 2.0, 4.2, 13.0, 26.0, 76.0, 44.0, 54.0, 44.0, 7.0, 28.0, 3.4, 13.5, 26.0, 0.1, 76.0, 0.85, 0.35), "Mikhail Tal was the eighth World Chess Champion and one of the fiercest attacking players in history. Famous for dazzling sacrifices and wild initiative, he captured the world title in 1960 by defeating Mikhail Botvinnik and won six Soviet Championships.", "Danish Gambit", "Sicilian Defense", "King's Indian Defense"),
    ("Rashid Nezhmetdinov", "No-Reverse-Gear Tactician", "attacker", (83.5, 85.0, 81.0, 2.5, 4.8, 14.0, 28.0, 74.0, 46.0, 55.0, 45.0, 7.5, 27.5, 3.6, 14.0, 27.0, 0.1, 78.0, 0.85, 0.35), "Rashid Nezhmetdinov was an International Master and elite checkers champion celebrated for relentless, forward-charging combinations. He won the Russian Championship five times and produced some of the most famous attacking sacrifices ever played.", "Evans Gambit", "Sicilian Defense", "Dutch Leningrad"),
    ("Tigran Petrosian", "Iron Squeeze & Prophylaxis Master", "squeeze", (89.5, 90.0, 89.0, 0.5, 2.2, 8.5, 14.0, 91.0, 22.0, 32.0, 35.0, 2.0, 24.5, 1.8, 6.5, 18.0, 0.4, 48.0, 0.65, 0.35), "Tigran Petrosian was the ninth World Chess Champion, earning the nickname 'Iron Tigran' for his near-impenetrable defensive skill and positional restraint. He held the title from 1963 to 1969, won four Soviet Championships, and represented the USSR on ten Olympiad teams.", "Colle System", "Caro-Kann Defense", "Queen's Indian Defense"),
    ("Gukesh Dommaraju", "Calculated Modern Attacking Grinder", "dynamic", (91.0, 91.0, 91.0, 0.0, 1.9, 8.0, 13.0, 89.0, 31.0, 43.0, 40.0, 4.0, 27.0, 2.0, 9.6, 22.0, 0.3, 66.0, 0.80, 0.30), "Gukesh Dommaraju became the youngest undisputed World Chess Champion in history in December 2024 at age 18. He blends sharp calculation and energetic initiative with strong late-game stamina and Olympiad gold-medal success.", "Italian Game", "Classical 1...e5", "King's Indian Defense"),
    ("Vassily Ivanchuk", "Genius & Volatile Tactician", "counterpunch", (88.5, 89.0, 87.0, 1.5, 3.1, 11.0, 21.0, 86.0, 33.0, 44.0, 41.0, 4.5, 28.0, 2.5, 11.2, 23.0, 0.3, 66.0, 0.75, 0.35), "Vassily Ivanchuk is a Ukrainian grandmaster famed for staggering tactical brilliance, deep knowledge, and emotional volatility at the board. He peaked at world number two and won major classical, rapid, and blitz world events.", "English Opening (1.c4)", "French Defense", "Nimzo-Indian Defense"),
    ("Anatoly Karpov", "Boa-Constrictor Precision Grinder", "technical", (91.0, 90.5, 91.5, -0.5, 1.8, 8.0, 12.0, 90.0, 24.0, 36.0, 38.0, 2.5, 26.5, 2.0, 7.5, 20.0, 0.4, 55.0, 0.75, 0.25), "Anatoly Karpov was the twelfth World Chess Champion and one of the most dominant tournament players in chess history. He held the undisputed world crown from 1975 to 1985, won FIDE title matches into the 1990s, and captured over 160 first-place tournament finishes.", "Queen's Gambit", "Caro-Kann Defense", "Queen's Gambit Declined"),
    ("Jose Raul Capablanca", "Effortless Endgame & Clarity Master", "technical", (91.5, 91.0, 92.0, -0.5, 1.7, 7.5, 11.0, 91.0, 24.0, 35.0, 37.0, 2.2, 27.0, 1.9, 6.8, 19.0, 0.4, 54.0, 0.75, 0.20), "Jose Raul Capablanca was the third World Chess Champion, famed for his crystal-clear positional intuition and endgame mastery. He held the world title from 1921 to 1927 and went an astonishing eight years without losing a classical tournament game.", "Four Knights Game", "Classical 1...e5", "Queen's Gambit Declined"),
    ("Paul Morphy", "Rapid Development & King Attacker", "attacker", (87.5, 89.0, 85.0, 2.5, 3.4, 11.5, 20.0, 80.0, 43.0, 53.0, 45.0, 7.0, 27.0, 3.2, 12.8, 24.0, 0.1, 77.0, 0.90, 0.20), "Paul Morphy was an American nineteenth-century prodigy widely considered the unofficial world champion of his era. His rapid piece development, open lines, and decisive attacking combinations defeated the strongest players in Europe.", "Evans Gambit", "Two Knights Defense", "Queen's Gambit Declined"),
    ("Magnus Carlsen", "Relentless Practical & Endgame Machine", "technical", (92.5, 92.0, 93.0, -0.5, 1.5, 7.0, 10.0, 92.0, 27.0, 39.0, 39.0, 3.0, 26.0, 2.3, 8.2, 21.0, 0.3, 60.0, 0.80, 0.30), "Magnus Carlsen is a five-time World Chess Champion and widely regarded as one of the greatest players of all time. He held the classical world title from 2013 to 2023, reached a peak rating of 2882, and won multiple World Rapid and Blitz titles.", "Reti Opening (1.Nf3)", "Caro-Kann Defense", "Queen's Gambit Declined"),
    ("Hikaru Nakamura", "Sharp Practical & Speed Tactician", "dynamic", (90.5, 90.5, 89.5, 1.0, 2.2, 9.0, 14.0, 87.5, 34.0, 45.0, 41.0, 4.5, 27.5, 2.4, 10.8, 23.0, 0.2, 68.0, 0.80, 0.30), "Hikaru Nakamura is a five-time U.S. Chess Champion, World Fischer Random champion, and one of the top speed-chess players in the world. He has ranked inside the global classical top three and built a massive online chess following.", "King's Gambit", "Scandinavian Defense", "King's Indian Defense"),
    ("Vladimir Kramnik", "Deep Positional & Endgame Fortress Builder", "squeeze", (91.0, 91.0, 91.0, 0.0, 1.8, 8.0, 12.0, 91.5, 23.0, 34.0, 36.0, 2.2, 25.5, 1.9, 6.8, 19.0, 0.4, 52.0, 0.70, 0.25), "Vladimir Kramnik was the fourteenth World Chess Champion, defeating Garry Kasparov in 2000 and later unifying the world title in 2006. Renowned for deep strategic understanding, tough defense, and precision in complex endgames.", "English Opening (1.c4)", "Caro-Kann Defense", "Semi-Slav Defense"),
    ("Bobby Fischer", "Crisp, Precision Tactical Striker", "dynamic", (92.0, 92.0, 91.5, 0.5, 1.7, 7.5, 12.0, 89.0, 33.0, 44.0, 41.0, 4.5, 26.5, 2.4, 10.2, 23.0, 0.2, 69.0, 0.85, 0.20), "Bobby Fischer was the eleventh World Chess Champion, winning the title in 1972 against Boris Spassky. Known for razor-sharp opening preparation, crystal-clear tactics, and a famous 20-game winning streak at the elite level in 1970-1971.", "Italian Game", "Sicilian Najdorf", "King's Indian Defense"),
    ("Michael Adams", "Practical & Flexible Counter-Puncher", "dynamic", (89.5, 89.5, 89.0, 0.5, 2.3, 9.5, 15.0, 87.5, 29.0, 41.0, 39.0, 3.5, 27.5, 2.2, 9.4, 21.0, 0.3, 63.0, 0.75, 0.25), "Michael Adams is a longtime British number one and World Championship semifinalist who peaked at world number four. Known for resourceful calculation, practical preparation, and strong team play across decades, he has won multiple British Championships.", "Scotch Game", "Classical 1...e5", "Nimzo-Indian Defense"),
    ("Emanuel Lasker", "Psychological & Practical Survivor", "counterpunch", (89.0, 88.0, 90.0, -1.0, 2.4, 9.5, 13.0, 91.5, 26.0, 38.0, 38.0, 3.0, 28.0, 2.5, 9.2, 21.0, 0.3, 58.0, 0.75, 0.40), "Emanuel Lasker held the World Chess Championship for a record 27 years from 1894 to 1921. Renowned for psychological resilience and finding tricky practical resources in difficult positions, he outlasted generations of top challengers.", "London System", "French Defense", "Queen's Gambit Declined"),
    ("Alexander Alekhine", "Relentless Combination & Attack Master", "attacker", (88.5, 89.5, 87.0, 1.5, 3.0, 10.5, 18.0, 84.0, 40.0, 51.0, 44.0, 6.0, 27.5, 3.0, 12.6, 25.0, 0.2, 74.0, 0.85, 0.30), "Alexander Alekhine was the fourth World Chess Champion, winning the title from Jose Raul Capablanca in 1927. Celebrated for deep attacking combinations and relentless initiative, he held the crown for most of his career until 1946.", "Vienna Game", "Alekhine's Defense", "King's Indian Defense"),
    ("Nigel Short", "Energetic & Attacking Match Player", "dynamic", (88.5, 88.5, 88.0, 0.5, 2.6, 10.0, 16.0, 86.5, 31.0, 42.0, 40.0, 4.0, 27.5, 2.3, 10.0, 22.0, 0.2, 65.0, 0.75, 0.30), "Nigel Short is a British grandmaster and 1993 World Championship challenger against Garry Kasparov who reached world number three. Famous for energetic attacking chess and gritty match play, he won numerous top international tournaments and British titles.", "Scotch Game", "Classical 1...e5", "King's Indian Defense"),
    ("Mikhail Botvinnik", "Scientific & Prepared Strategist", "technical", (90.0, 90.5, 89.5, 0.5, 2.1, 8.5, 14.0, 88.0, 26.0, 38.0, 39.0, 3.0, 26.5, 2.0, 8.0, 21.0, 0.3, 58.0, 0.75, 0.25), "Mikhail Botvinnik was the sixth World Chess Champion and a foundational figure of the Soviet chess school. He won the world title three times between 1948 and 1963 and treated chess preparation and analysis like a science.", "English Opening (1.c4)", "French Defense", "Slav Defense"),
    ("Wilhelm Steinitz", "First World Champion & Defender", "squeeze", (87.5, 87.5, 87.5, 0.0, 2.9, 10.5, 17.0, 89.0, 24.0, 36.0, 38.0, 2.5, 26.5, 2.2, 7.8, 20.0, 0.3, 53.0, 0.70, 0.35), "Wilhelm Steinitz became the first official World Chess Champion in 1886 and held the title until 1894. He pioneered modern positional principles, arguing that defense and accumulated small advantages beat premature attacks.", "Queen's Gambit", "Steinitz Defense (1...e5 2...d6)", "Queen's Gambit Declined"),
    ("Francois-Andre Danican Philidor", "Pawn-Structure & Slow-Build Strategist", "squeeze", (86.5, 86.5, 87.0, -0.5, 3.1, 11.0, 17.0, 88.0, 22.0, 34.0, 37.0, 2.0, 26.0, 2.1, 7.2, 23.0, 0.3, 50.0, 0.65, 0.30), "Francois-Andre Danican Philidor was the dominant chess player of the eighteenth century and a renowned composer. Ahead of his time, he showed that pawns are the soul of chess and pioneered coordinated pawn-and-piece play.", "Vienna Game", "Philidor Defense", "Queen's Gambit Declined"),
    ("Viswanathan Anand", "Fast-Calculating Tactical All-Rounder", "dynamic", (90.0, 90.5, 89.0, 1.0, 2.4, 9.0, 15.0, 87.0, 30.0, 41.0, 40.0, 3.8, 28.0, 2.3, 9.8, 22.0, 0.3, 64.0, 0.80, 0.25), "Viswanathan Anand is a five-time World Chess Champion and a pioneer who helped spark India's modern chess boom. He won the undisputed world championship in 2007 and defended it through 2012 while claiming multiple World Rapid titles.", "Italian Game", "Classical 1...e5", "Nimzo-Indian Defense"),
    ("Ding Liren", "Calm & Resilient World Champion", "squeeze", (90.5, 90.5, 90.5, 0.0, 2.0, 8.5, 13.0, 90.5, 24.0, 35.0, 37.0, 2.3, 26.5, 1.9, 7.5, 19.0, 0.4, 54.0, 0.70, 0.30), "Ding Liren became the seventeenth World Chess Champion in 2023 after defeating Ian Nepomniachtchi in a dramatic match. Known for calm composure under pressure, resourceful defense, and a historic 100-game unbeaten classical streak earlier in his career.", "Colle System", "Caro-Kann Defense", "Slav Defense"),
    ("Max Euwe", "Logical & All-Around World Champion", "technical", (88.5, 88.5, 88.0, 0.5, 2.6, 10.0, 16.0, 87.0, 26.0, 38.0, 38.0, 2.8, 27.5, 2.1, 8.4, 20.0, 0.3, 57.0, 0.70, 0.30), "Max Euwe was the fifth World Chess Champion, defeating Alexander Alekhine in 1935 and later serving as FIDE president. A mathematician by training, he favored logical, balanced chess and strong practical preparation.", "Queen's Gambit", "French Defense", "Queen's Gambit Declined"),
    ("Vasily Smyslov", "Harmonious Positional & Endgame Master", "technical", (89.5, 89.5, 90.0, -0.5, 2.2, 9.0, 14.0, 88.5, 25.0, 37.0, 38.0, 2.5, 27.0, 2.0, 7.6, 20.0, 0.4, 56.0, 0.75, 0.25), "Vasily Smyslov was the seventh World Chess Champion, winning the crown from Mikhail Botvinnik in 1957. Celebrated for smooth positional harmony and remarkable endgame technique, he also excelled in classical baritone singing.", "English Opening (1.c4)", "Caro-Kann Defense", "Grunfeld Defense"),
    ("Viktor Korchnoi", "Stubborn Counter-Attacking Fighter", "counterpunch", (88.5, 88.5, 88.5, 0.0, 2.8, 10.0, 16.0, 90.5, 30.0, 41.0, 39.0, 3.5, 27.0, 2.5, 10.2, 22.0, 0.3, 63.0, 0.75, 0.40), "Viktor Korchnoi was one of the strongest grandmasters never to hold the world title, contesting two World Championship matches against Anatoly Karpov. Famous for ferocious fighting spirit and stubborn defense, he remained competitive into his eighties.", "English Opening (1.c4)", "French Defense", "King's Indian Defense"),
    ("Aron Nimzowitsch", "Hypermodern Blockade & Restraint Pioneer", "squeeze", (87.5, 88.0, 87.5, 0.0, 2.8, 10.5, 17.0, 88.5, 24.0, 35.0, 37.0, 2.3, 25.0, 2.2, 8.2, 18.0, 0.3, 53.0, 0.70, 0.30), "Aron Nimzowitsch was a Latvian-Danish grandmaster and a founding father of hypermodern chess. Through his influential book 'My System,' he popularized blockading pawns, controlling key squares from afar, and creating tension.", "Nimzo-Larsen Attack (1.b3)", "French Defense", "Nimzo-Indian Defense"),
    ("Akiba Rubinstein", "Rook & Pawn Endgame Virtuoso", "technical", (89.5, 89.0, 91.0, -1.5, 2.2, 8.5, 14.0, 88.5, 23.0, 35.0, 37.0, 2.2, 27.2, 1.9, 7.0, 19.0, 0.4, 52.0, 0.75, 0.25), "Akiba Rubinstein was one of the strongest players in the world before World War I and a benchmark endgame technician. Though world title matches were interrupted by war, he won major consecutive super-tournaments and set standards in rook endgames.", "Queen's Gambit", "French Defense", "Queen's Gambit Declined"),
    ("Adolf Anderssen", "Romantic Gambit & Attacking Legend", "attacker", (84.5, 86.0, 82.0, 2.5, 4.4, 13.5, 25.0, 76.0, 44.0, 53.0, 44.0, 7.0, 28.0, 3.3, 13.0, 25.0, 0.1, 75.0, 0.85, 0.30), "Adolf Anderssen was a German chess master and leading figure of the Romantic era, winning major tournaments in London (1851) and Baden-Baden (1870). He produced immortal attacking games—including the 'Immortal Game' and 'Evergreen Game'—full of daring sacrifices.", "King's Gambit", "Classical 1...e5", "Dutch Defense"),
    ("Howard Staunton", "Classical Strategist & 1.c4 Pioneer", "technical", (87.0, 87.0, 87.0, 0.0, 3.0, 10.5, 17.0, 86.5, 25.0, 37.0, 38.0, 2.8, 27.0, 2.1, 8.0, 20.0, 0.3, 56.0, 0.70, 0.25), "Howard Staunton was the leading English chess player of the 1840s and a key figure in standardizing modern chess pieces and rules. He won an 1843 match against Pierre Saint-Amant and helped popularize strategic opening play including 1.c4.", "English Opening (1.c4)", "Classical 1...e5", "Queen's Gambit Declined"),
    ("Fabiano Caruana", "Deep-Prep Modern Classical Grinder", "technical", (91.5, 92.0, 91.0, 0.5, 1.8, 7.5, 13.0, 89.5, 28.0, 40.0, 40.0, 3.2, 27.0, 2.1, 8.5, 21.0, 0.3, 61.0, 0.80, 0.25), "Fabiano Caruana is an Italian-American grandmaster and 2018 World Championship challenger who reached a peak rating of 2844. He is famous for deep opening work, high classical accuracy, and winning major super-tournaments including the 2014 Sinquefield Cup.", "Italian Game", "Petrov Defense", "Nimzo-Indian Defense"),
    ("Ian Nepomniachtchi", "Fast-Paced Tactical & Dynamic Fighter", "dynamic", (89.5, 90.0, 88.0, 1.5, 2.6, 10.0, 18.0, 86.0, 33.0, 43.0, 41.0, 4.2, 27.5, 2.4, 10.5, 23.0, 0.2, 67.0, 0.80, 0.30), "Ian Nepomniachtchi is a two-time World Championship challenger (2021 and 2023) and two-time Russian Champion. Known for rapid tactical intuition and energetic play, he consistently contends near the top of world chess.", "Scotch Game", "Classical 1...e5", "Nimzo-Indian Defense"),
    ("Judit Polgar", "Fearless Tactical Giant-Killer", "attacker", (88.5, 89.0, 87.0, 1.5, 3.0, 10.5, 18.0, 83.0, 39.0, 50.0, 43.0, 5.8, 27.5, 2.9, 12.2, 24.0, 0.2, 73.0, 0.85, 0.30), "Judit Polgar is by far the strongest female chess player in history and the only woman to cross 2700 Elo and reach the world top eight. Famous for fearless attacking chess, she defeated eleven current or former world champions in classical or rapid/blitz games.", "Sicilian Grand Prix Attack", "Alekhine's Defense", "King's Indian Defense"),
    ("Veselin Topalov", "Uncompromising & Dynamic Fighter", "dynamic", (90.0, 90.5, 88.5, 1.5, 2.5, 9.5, 16.0, 86.0, 35.0, 46.0, 42.0, 4.8, 27.0, 2.5, 11.2, 24.0, 0.2, 70.0, 0.80, 0.30), "Veselin Topalov is a former FIDE World Champion (2005) and longtime world number one known for fearless, high-tension chess. He captured major super-tournaments like Linares and Sofia with uncompromising fighting spirit.", "Catalan Opening", "Sicilian Defense", "King's Indian Defense"),
    ("Javokhir Sindarov", "Sharp Modern Tactical & Dynamic Player", "dynamic", (90.0, 90.5, 89.5, 0.5, 2.2, 9.0, 15.0, 88.0, 31.0, 42.0, 40.0, 3.8, 27.2, 2.2, 9.9, 22.0, 0.3, 66.0, 0.80, 0.25), "Javokhir Sindarov is an Uzbek grandmaster and Chess Olympiad gold medalist who became one of the youngest grandmasters in history. Known for sharp calculation and fighting ambition, he has made strong marks in top-level classical and knockout events.", "Scotch Game", "Classical 1...e5", "Nimzo-Indian Defense"),
    ("David Bronstein", "Imaginative & Fighting Tactician", "counterpunch", (88.5, 89.0, 87.5, 1.0, 2.9, 10.5, 18.0, 87.0, 34.0, 45.0, 41.0, 4.5, 27.5, 2.6, 11.4, 23.0, 0.2, 68.0, 0.80, 0.35), "David Bronstein was a Soviet grandmaster who tied the 1951 World Championship match against Mikhail Botvinnik (12-12) to retain his title. Celebrated for original ideas, tactical imagination, and fighting spirit, he also co-authored the classic Zurich 1953 tournament book.", "Vienna Game", "Alekhine's Defense", "King's Indian Defense"),
    ("Sergei Karjakin", "Tenacious Defender & Counter-Striker", "counterpunch", (90.0, 90.0, 90.0, 0.0, 2.1, 8.5, 13.0, 91.0, 26.0, 38.0, 38.0, 2.8, 26.8, 2.1, 8.3, 20.0, 0.4, 57.0, 0.70, 0.35), "Sergei Karjakin is a former prodigy and 2016 World Championship challenger against Magnus Carlsen. Earning the nickname 'Minister of Defense' for stubborn tenacity in tough spots, he has also won World Rapid and Blitz titles.", "London System", "Caro-Kann Defense", "Slav Defense"),
    ("Miguel Najdorf", "Sharp Sicilian & Counter-Attacking Specialist", "dynamic", (88.5, 89.0, 88.0, 0.5, 2.7, 10.0, 17.0, 87.0, 33.0, 44.0, 41.0, 4.2, 27.5, 2.4, 10.6, 23.0, 0.2, 68.0, 0.80, 0.30), "Miguel Najdorf was an Argentine grandmaster and longtime world top-ten player whose name is immortalized in the Sicilian Najdorf Defense. He won numerous international tournaments, set a blindfold simultaneous record, and helped organize major chess events.", "Scotch Game", "Sicilian Najdorf", "Benoni Defense"),
    ("Siegbert Tarrasch", "Principled & Open-Piece Strategist", "technical", (88.0, 88.0, 88.0, 0.0, 2.7, 10.0, 16.0, 87.0, 27.0, 39.0, 39.0, 3.0, 27.0, 2.1, 8.5, 21.0, 0.3, 59.0, 0.75, 0.25), "Siegbert Tarrasch was one of the strongest players in the world around the turn of the twentieth century and an influential chess teacher. He championed principled development, active pieces, and clear strategic plans across four major tournament wins in a row.", "Queen's Gambit", "French Defense", "Tarrasch Defense"),
    ("Reuben Fine", "Logical Strategist & Endgame Author", "technical", (89.0, 89.0, 90.0, -0.5, 2.3, 9.0, 14.0, 88.5, 25.0, 36.0, 38.0, 2.6, 26.8, 2.0, 7.8, 20.0, 0.4, 56.0, 0.75, 0.25), "Reuben Fine was an American grandmaster and leading contender in the 1938 AVRO tournament who co-authored Basic Chess Endings. Renowned for clear strategic logic, endgame authority, and disciplined all-around play.", "Queen's Gambit", "French Defense", "Queen's Gambit Declined"),
    ("Boris Spassky", "Energetic & Dynamic Attacking Fighter", "dynamic", (89.5, 90.0, 88.5, 1.0, 2.5, 9.5, 16.0, 86.5, 34.0, 45.0, 41.0, 4.5, 27.5, 2.4, 10.8, 23.0, 0.2, 69.0, 0.80, 0.30), "Boris Spassky was the tenth World Chess Champion, praised for his effortless switch between attacking, positional, and endgame chess. He captured the world crown in 1969 against Tigran Petrosian and won multiple Olympiad medals.", "Scotch Game", "Sicilian Defense", "King's Indian Defense"),
    ("Paul Keres", "Versatile Attacking & Classical Master", "dynamic", (89.0, 89.5, 88.0, 1.0, 2.7, 10.0, 17.0, 86.0, 33.0, 44.0, 41.0, 4.2, 27.5, 2.4, 10.4, 22.0, 0.2, 66.0, 0.80, 0.30), "Paul Keres was one of the greatest players never to become World Champion, finishing runner-up in the Candidates multiple times across decades. Known for energetic attacking play and deep classical skill, he won dozens of top tournaments.", "Scotch Game", "Sicilian Scheveningen", "Queen's Gambit Declined"),
    ("Jan Timman", "Fighting Modern Classical Grandmaster", "counterpunch", (88.5, 88.5, 88.0, 0.5, 2.7, 10.0, 17.0, 87.5, 29.0, 40.0, 39.0, 3.5, 27.5, 2.2, 9.6, 21.0, 0.3, 62.0, 0.75, 0.30), "Jan Timman was the leading Dutch grandmaster of the 1970s and 1980s and a World Championship challenger in 1993. Known for fighting spirit in complex middlegames and endgames, he captured numerous prestigious international tournaments.", "English Opening (1.c4)", "Sicilian Defense", "Queen's Gambit Declined"),
    ("Bent Larsen", "Unorthodox & Provocative Fighter", "counterpunch", (87.5, 88.0, 86.5, 1.0, 3.3, 11.5, 20.0, 85.0, 34.0, 45.0, 40.0, 4.2, 28.5, 2.6, 11.5, 23.0, 0.2, 67.0, 0.80, 0.35), "Bent Larsen was Denmark's greatest chess player and a major challenger in the 1960s and 1970s. He won numerous elite tournaments—including beating top Soviets—by steering games into unbalanced, unconventional territory.", "Larsen's Opening (1.b3)", "Scandinavian Defense", "Dutch Defense"),
    ("Anish Giri", "Sturdy & Technically Disciplined Player", "squeeze", (91.0, 91.0, 90.5, 0.5, 1.7, 8.0, 12.0, 90.5, 23.0, 34.0, 37.0, 2.2, 26.2, 1.8, 6.7, 19.0, 0.4, 53.0, 0.70, 0.25), "Anish Giri is a Dutch grandmaster, multi-time Dutch champion, and longtime world top-ten fixture. Recognized for thorough preparation, sturdy defense, and clean technical execution, he has won major classical tournaments including Tata Steel.", "London System", "Caro-Kann Defense", "Queen's Gambit Declined"),
    ("Richard Reti", "Hypermodern Flank & Flexible Piece Player", "squeeze", (88.0, 88.0, 88.0, 0.0, 2.7, 10.0, 16.0, 88.5, 25.0, 36.0, 38.0, 2.5, 25.8, 2.1, 8.0, 18.0, 0.3, 55.0, 0.70, 0.30), "Richard Reti was a Czechoslovak grandmaster and leading hypermodern theorist of the 1920s. Famous for developing knights toward the center before committing pawns and for famous endgame studies, he ended Capablanca's eight-year undefeated streak in 1924.", "Reti Opening (1.Nf3)", "Caro-Kann Defense", "Old Indian Defense"),
    ("Maxime Vachier-Lagrave", "Sharp Sicilian & Tactical Specialist", "dynamic", (89.5, 90.0, 88.5, 1.0, 2.5, 9.5, 16.0, 86.5, 34.0, 44.0, 41.0, 4.3, 27.5, 2.4, 10.7, 23.0, 0.2, 68.0, 0.80, 0.30), "Maxime Vachier-Lagrave is France's top grandmaster, a Candidates tournament contender, and a World Blitz champion. Famous for razor-sharp tactical calculation and deep opening commitment, he thrives in high-tension positions.", "Scotch Game", "Sicilian Najdorf", "Grunfeld Defense"),
    ("Efim Geller", "Sharp Sicilian & Tactical Fighter", "dynamic", (88.5, 89.0, 87.5, 1.0, 2.8, 10.0, 17.0, 85.5, 33.0, 44.0, 41.0, 4.3, 27.5, 2.4, 10.6, 23.0, 0.2, 67.0, 0.80, 0.30), "Efim Geller was a Soviet grandmaster and multi-time World Championship Candidate who won the Soviet Championship twice. Famous for his deep knowledge of sharp openings and strong lifetime plus scores against several world champions.", "Scotch Game", "Sicilian Dragon", "King's Indian Defense"),
    ("Frank Marshall", "Gambit & Kingside Stormer", "attacker", (84.0, 85.0, 82.0, 2.0, 4.5, 13.5, 25.0, 77.0, 41.0, 51.0, 43.0, 6.2, 28.5, 3.1, 12.0, 25.0, 0.1, 72.0, 0.85, 0.30), "Frank Marshall was a long-reigning United States Chess Champion and premier attacking grandmaster of the early twentieth century. He won the U.S. title multiple times and became famous for swashbuckling kingside assaults and gambit ideas.", "Vienna Gambit", "Classical 1...e5", "Queen's Gambit Declined"),
    ("Harry Nelson Pillsbury", "Kingside Breakthrough & Attacking Pioneer", "attacker", (86.5, 87.5, 85.0, 1.5, 3.5, 11.5, 21.0, 81.0, 38.0, 49.0, 42.0, 5.5, 27.5, 2.8, 11.6, 24.0, 0.2, 71.0, 0.85, 0.30), "Harry Nelson Pillsbury was an American chess star of the 1890s who burst onto the world stage by winning the 1895 Hastings tournament ahead of top champions. Famed for bold kingside attacks and blindfold chess exhibitions, he combined central control with sharp assaults.", "Queen's Gambit (Attacking d4/e5/f4)", "Sicilian Defense", "Dutch Defense"),
    ("Johannes Zukertort", "Flexible Positional & Tactical Pioneer", "technical", (87.0, 87.0, 87.0, 0.0, 3.0, 10.5, 17.0, 86.5, 27.0, 38.0, 39.0, 3.0, 27.0, 2.2, 8.6, 20.0, 0.3, 58.0, 0.70, 0.25), "Johannes Zukertort was one of the strongest chess masters of the 1870s and 1880s and contested the inaugural official World Championship match in 1886 against Wilhelm Steinitz. He won the famed 1883 London tournament ahead of all rivals and pioneered flexible opening ideas.", "Reti Opening (1.Nf3)", "Caro-Kann Defense", "Slav Defense"),
]


def value_to_rank_50(val, metric_key):
    lo, hi = METRIC_RANK_BOUNDS[metric_key]
    if hi <= lo:
        return 25.0
    ratio = (float(val) - lo) / (hi - lo)
    clamped = max(0.0, min(1.0, ratio))
    return 1.0 + clamped * 49.0


def vector_to_ranks_50(vec):
    return [value_to_rank_50(val, key) for val, key in zip(vec, METRIC_KEYS)]


LEGEND_RANK_PROFILES = [
    (p[0], p[1], p[2], vector_to_ranks_50(p[3]), p[4], p[5], p[6], p[7])
    for p in PLAYERS_50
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
    user_ranks = vector_to_ranks_50(user_raw_vec)

    # Indices in METRIC_KEYS: 8=Forcing_%, 9=Territory_%, 11=KingZone_Moves, 14=Chaos_Index, 17=Practical_Aggression
    user_aggr_rank = (
        user_ranks[8] + user_ranks[9] + user_ranks[11] + user_ranks[14] + user_ranks[17]
    ) / 5.0

    blunder = df["Blunder_Rate_%"].mean()
    tilt = df["Tilt_Contagion_%"].mean()
    drift = df["Endgame_Drift_%"].mean()
    mob = df["Opp_Avg_Mobility"].mean()

    max_l1 = sum(49.0 * w for w in METRIC_WEIGHTS)

    best = None
    for name, tag, lane, legend_ranks, bio, w_op, b_e4, b_d4 in LEGEND_RANK_PROFILES:
        legend_aggr_rank = (
            legend_ranks[8] + legend_ranks[9] + legend_ranks[11] + legend_ranks[14] + legend_ranks[17]
        ) / 5.0

        lane_mismatch = 0.0
        if user_aggr_rank >= 36.0 and lane in ("squeeze", "technical"):
            lane_mismatch = (user_aggr_rank - 35.0) * 18.0
        elif user_aggr_rank <= 18.0 and lane in ("attacker", "dynamic"):
            lane_mismatch = (19.0 - user_aggr_rank) * 18.0

        l1_dist = (
            sum(abs(u_r - l_r) * w for u_r, l_r, w in zip(user_ranks, legend_ranks, METRIC_WEIGHTS))
            + abs(user_aggr_rank - legend_aggr_rank) * 4.0
            + lane_mismatch
        )
        sim = max(5.0, min(99.5, round(100.0 * (1.0 - (l1_dist / (max_l1 + 250.0))), 1)))
        candidate = {
            "Player": name,
            "Style_Tag": tag,
            "Match_%": sim,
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
            f"Stop Move 26+ Drift (+{drift:.1f}% accuracy drop): pace your clock earlier and favor "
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
st.caption("20 Moneyball metrics across 5, 10, 20, or 50 games—returning one overall player match.")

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
                f"**Playing Style:** {one_match['Style_Tag']}"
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
            st.dataframe(df[METRIC_KEYS].mean().round(2).to_frame(name="Average").T, width="stretch")

            st.subheader(f"Per-Game Breakdown ({len(df)} games)")
            st.dataframe(df, width="stretch")

            st.download_button("Download CSV", df.to_csv(index=False), "moneyball_20_match.csv", "text/csv")

with st.expander("Browse All 50 Players & Their Recommended Openings"):
    roster_df = pd.DataFrame([
        {
            "#": idx + 1,
            "Player": p[0],
            "Playing Style": p[1],
            "White": p[5],
            "Black vs. e4": p[6],
            "Black vs. d4": p[7],
            "Two-Sentence Bio & Achievements": p[4],
        }
        for idx, p in enumerate(PLAYERS_50)
    ])
    st.dataframe(roster_df, width="stretch")

with st.expander("Metric Dictionary (All 20 Metrics)"):
    for k, v in METRIC_DICTIONARY.items():
        st.markdown(f"- **{k}:** {v}")
def match_single_player_20_metrics(df):
    user_raw_vec = [df[col].mean() for col in METRIC_KEYS]
    user_ranks = vector_to_ranks_50(user_raw_vec)

    # Indices in METRIC_KEYS: 8=Forcing_%, 9=Territory_%, 11=KingZone_Moves, 14=Chaos_Index, 17=Practical_Aggression
    user_aggr_rank = (
        user_ranks[8] + user_ranks[9] + user_ranks[11] + user_ranks[14] + user_ranks[17]
    ) / 5.0

    blunder = df["Blunder_Rate_%"].mean()
    tilt = df["Tilt_Contagion_%"].mean()
    drift = df["Endgame_Drift_%"].mean()
    mob = df["Opp_Avg_Mobility"].mean()

    max_l1 = sum(49.0 * w for w in METRIC_WEIGHTS)

    candidates = []
    for name, tag, lane, legend_ranks, bio, w_op, b_e4, b_d4 in LEGEND_RANK_PROFILES:
        legend_aggr_rank = (
            legend_ranks[8] + legend_ranks[9] + legend_ranks[11] + legend_ranks[14] + legend_ranks[17]
        ) / 5.0

        lane_mismatch = 0.0
        if user_aggr_rank >= 36.0 and lane in ("squeeze", "technical"):
            lane_mismatch = (user_aggr_rank - 35.0) * 18.0
        elif user_aggr_rank <= 18.0 and lane in ("attacker", "dynamic"):
            lane_mismatch = (19.0 - user_aggr_rank) * 18.0

        base_dist = sum(abs(u_r - l_r) * w for u_r, l_r, w in zip(user_ranks, legend_ranks, METRIC_WEIGHTS))
        aggr_diff = abs(user_aggr_rank - legend_aggr_rank) * 4.0
        total_dist = base_dist + aggr_diff + lane_mismatch
        
        sim = max(5.0, min(99.5, round(100.0 * (1.0 - (total_dist / (max_l1 + 250.0))), 1)))
        
        candidates.append({
            "Player": name,
            "Style_Tag": tag,
            "Lane": lane,
            "Match_%": sim,
            "Total_Dist": round(total_dist, 1),
            "Base_Dist": round(base_dist, 1),
            "Penalty": round(lane_mismatch, 1),
            "Legend_Aggr_Rank": round(legend_aggr_rank, 1),
            "Bio": bio,
            "White_Opening": w_op,
            "Black_vs_e4": b_e4,
            "Black_vs_d4": b_d4,
        })

    # Sort highest match % first
    candidates.sort(key=lambda x: x["Match_%"], reverse=True)
    best = candidates[0]
    top_5 = candidates[:5]

    if tilt >= 30.0:
        best_fix = (
            f"Break Tilt Contagion ({tilt:.1f}%): after any error dropping Win% by 10+ points, "
            "pause and play a calm, non-forcing stabilizing move instead of chasing immediate tactics."
        )
    elif drift >= 6.0:
        best_fix = (
            f"Stop Move 26+ Drift (+{drift:.1f}% accuracy drop): pace your clock earlier and favor "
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

    debug_info = {
        "user_aggr_rank": round(user_aggr_rank, 2),
        "user_ranks": dict(zip(METRIC_KEYS, [round(r, 1) for r in user_ranks])),
        "top_5": top_5
    }

    return best, best_fix, debug_info


