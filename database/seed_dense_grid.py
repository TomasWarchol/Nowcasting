"""
seed_dense_grid.py
==================
Idempotentnie zasila dw.Dim_Lokalizacja do 238 lokalizacji (swieza baza) w granicach Polski:
  1. Zachowuje istniejace 50 miast z 08_seed_dimensions.sql bez zmian.
  2. Dodaje 162 miasta powiatowe i regionalne ze wszystkich 16 wojewodztw.
  3. Uzupelnia luki regularna siatka (0.34 deg lat x 0.50 deg lon) przefiltrowana przez
     wielokat granic Polski (ray-casting). Wchodza tylko punkty odlegle o >= 25 km od
     istniejacych, a miasta pokrywaja juz prawie caly kraj, stad 26 punktow siatki.

Uzycie:
  python database/seed_dense_grid.py
"""

from __future__ import annotations
import math
import sys
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "etl"))
from db import get_engine  # noqa: E402

# Przyblizony wielokat granic Polski (lat, lon) zgodnie z ruchem wskazowek zegara
POLAND_POLYGON: list[tuple[float, float]] = [
    (53.92, 14.22),  # Swinoujscie
    (54.18, 15.55),  # Kolobrzeg
    (54.55, 16.85),  # Ustka
    (54.83, 18.30),  # Jastrzebia Gora
    (54.60, 18.82),  # Hel
    (54.36, 19.63),  # Krynica Morska / granica z Obwodem
    (54.35, 20.60),  # Bartoszyce N
    (54.34, 22.35),  # Goldap N
    (54.36, 22.80),  # Wizajny (trojstyk PL-LT-RU)
    (54.05, 23.48),  # Sejny E
    (53.52, 23.68),  # Sokolka E
    (53.15, 23.90),  # Bialystok / Bobrowniki
    (52.70, 23.94),  # Bialowieza
    (52.28, 23.52),  # Terespol / Janow Podl.
    (51.55, 23.62),  # Wlodawa
    (51.12, 23.85),  # Dorohusk
    (50.82, 24.08),  # Hrubieszow / Zosin (najdalej na E)
    (50.36, 23.60),  # Belzec / Lubaczow
    (49.80, 23.02),  # Medyka / Przemysl
    (49.02, 22.85),  # Bieszczady / Krzemieniec (najdalej na S)
    (49.28, 22.10),  # Komancza
    (49.40, 21.30),  # Dukla / Konieczna
    (49.30, 20.45),  # Pieniny
    (49.18, 19.95),  # Tatry / Rysy
    (49.45, 19.35),  # Babia Gora / Orawa
    (49.50, 18.85),  # Istebna / Trojstyk PL-CZ-SK
    (49.80, 18.55),  # Cieszyn / Jastrzebie
    (49.98, 18.18),  # Chalupki / Raciborz
    (50.18, 17.55),  # Glubczyce / Prudnik
    (50.32, 16.95),  # Ladek-Zdroj
    (50.12, 16.65),  # Miedzylesie
    (50.45, 16.25),  # Kudowa-Zdroj
    (50.74, 15.73),  # Sniezka / Karpacz
    (50.88, 14.82),  # Bogatynia / Turoszow
    (51.15, 14.99),  # Zgorzelec
    (51.55, 14.74),  # Leknica
    (52.08, 14.70),  # Gubin
    (52.35, 14.55),  # Slubice
    (52.60, 14.60),  # Kostrzyn n. Odra
    (52.85, 14.13),  # Cedynia / Osinow Dolny (najdalej na W)
    (53.26, 14.42),  # Gryfino
    (53.55, 14.28),  # Nowe Warpno
]

# 162 dodatkowe miasta powiatowe i regionalne we wszystkich 16 wojewodztwach
EXTRA_CITIES: list[tuple[str, str, float, float]] = [
    # zachodniopomorskie
    ("Swinoujscie", "zachodniopomorskie", 53.9105, 14.2471),
    ("Kolobrzeg", "zachodniopomorskie", 54.1759, 15.5834),
    ("Szczecinek", "zachodniopomorskie", 53.7079, 16.6994),
    ("Bialogard", "zachodniopomorskie", 54.0069, 15.9875),
    ("Walcz", "zachodniopomorskie", 53.2779, 16.4712),
    ("Drawsko Pom.", "zachodniopomorskie", 53.5305, 15.8099),
    ("Gryfice", "zachodniopomorskie", 53.9144, 15.1991),
    ("Kamien Pom.", "zachodniopomorskie", 53.9685, 14.7725),
    ("Pyrzyce", "zachodniopomorskie", 53.1449, 14.8926),
    ("Mysliborz", "zachodniopomorskie", 52.9242, 14.8669),
    ("Choszczno", "zachodniopomorskie", 53.1683, 15.4193),
    ("Slawno", "zachodniopomorskie", 54.3627, 16.6787),
    # pomorskie
    ("Chojnice", "pomorskie", 53.6962, 17.5579),
    ("Lebork", "pomorskie", 54.5392, 17.7501),
    ("Hel", "pomorskie", 54.6081, 18.8013),
    ("Tczew", "pomorskie", 54.0924, 18.7779),
    ("Malbork", "pomorskie", 54.0359, 19.0266),
    ("Kwidzyn", "pomorskie", 53.7249, 18.9311),
    ("Wejherowo", "pomorskie", 54.6056, 18.2356),
    ("Kartuzy", "pomorskie", 54.3342, 18.1984),
    ("Koscierzyna", "pomorskie", 54.1221, 17.9810),
    ("Bytow", "pomorskie", 54.1704, 17.4908),
    ("Starogard Gd.", "pomorskie", 53.9675, 18.5262),
    ("Czluchow", "pomorskie", 53.6646, 17.3596),
    # warminsko-mazurskie
    ("Elk", "warminsko-mazurskie", 53.8281, 22.3647),
    ("Gizycko", "warminsko-mazurskie", 54.0384, 21.7644),
    ("Ostroda", "warminsko-mazurskie", 53.6967, 19.9649),
    ("Ilawa", "warminsko-mazurskie", 53.5964, 19.5666),
    ("Mragowo", "warminsko-mazurskie", 53.8644, 21.3051),
    ("Ketrzyn", "warminsko-mazurskie", 54.0768, 21.3752),
    ("Szczytno", "warminsko-mazurskie", 53.5626, 20.9853),
    ("Bartoszyce", "warminsko-mazurskie", 54.2535, 20.8082),
    ("Goldap", "warminsko-mazurskie", 54.3064, 22.3036),
    ("Pisz", "warminsko-mazurskie", 53.6274, 21.8125),
    ("Lidzbark Warm.", "warminsko-mazurskie", 54.1243, 20.5797),
    ("Nidzica", "warminsko-mazurskie", 53.3585, 20.4254),
    # podlaskie
    ("Augustow", "podlaskie", 53.8434, 22.9797),
    ("Hajnowka", "podlaskie", 52.7433, 23.5812),
    ("Bielsk Podlaski", "podlaskie", 52.7681, 23.1920),
    ("Zambrow", "podlaskie", 52.9855, 22.2435),
    ("Grajewo", "podlaskie", 53.6473, 22.4553),
    ("Siemiatycze", "podlaskie", 52.4272, 22.8623),
    ("Sokolka", "podlaskie", 53.4072, 23.5023),
    ("Sejny", "podlaskie", 54.1072, 23.3478),
    # lubuskie
    ("Slubice", "lubuskie", 52.3492, 14.5606),
    ("Swiebodzin", "lubuskie", 52.2484, 15.5335),
    ("Miedzyrzecz", "lubuskie", 52.4443, 15.5781),
    ("Strzelce Kraj.", "lubuskie", 52.8780, 15.5320),
    ("Krosno Odrz.", "lubuskie", 52.0528, 15.0987),
    ("Zary", "lubuskie", 51.6420, 15.1373),
    ("Zagan", "lubuskie", 51.6175, 15.3149),
    ("Nowa Sol", "lubuskie", 51.8054, 15.7165),
    ("Wschowa", "lubuskie", 51.8034, 16.3168),
    # wielkopolskie
    ("Konin", "wielkopolskie", 52.2230, 18.2512),
    ("Leszno", "wielkopolskie", 51.8403, 16.5749),
    ("Gniezno", "wielkopolskie", 52.5349, 17.5826),
    ("Wrzesnia", "wielkopolskie", 52.3251, 17.5652),
    ("Srem", "wielkopolskie", 52.0887, 17.0151),
    ("Rawicz", "wielkopolskie", 51.6092, 16.8576),
    ("Krotoszyn", "wielkopolskie", 51.6987, 17.4368),
    ("Jarocin", "wielkopolskie", 51.9727, 17.5026),
    ("Szamotuly", "wielkopolskie", 52.6122, 16.5778),
    ("Wagrowiec", "wielkopolskie", 52.8087, 17.1997),
    ("Zlotow", "wielkopolskie", 53.3627, 17.0408),
    ("Czarnkow", "wielkopolskie", 52.9035, 16.5645),
    ("Miedzychod", "wielkopolskie", 52.5999, 15.8891),
    ("Nowy Tomysl", "wielkopolskie", 52.3168, 16.1277),
    ("Wolsztyn", "wielkopolskie", 52.1157, 16.1131),
    ("Kolo", "wielkopolskie", 52.2002, 18.6387),
    ("Turek", "wielkopolskie", 52.0156, 18.5006),
    ("Kepno", "wielkopolskie", 51.2785, 17.9890),
    # kujawsko-pomorskie
    ("Inowroclaw", "kujawsko-pomorskie", 52.7931, 18.2600),
    ("Brodnica", "kujawsko-pomorskie", 53.2597, 19.3963),
    ("Swiecie", "kujawsko-pomorskie", 53.4095, 18.4475),
    ("Tuchola", "kujawsko-pomorskie", 53.5879, 17.8591),
    ("Naklo n. Notecia", "kujawsko-pomorskie", 53.1422, 17.6018),
    ("Znin", "kujawsko-pomorskie", 52.8496, 17.7199),
    ("Mogilno", "kujawsko-pomorskie", 52.6584, 17.9510),
    ("Rypin", "kujawsko-pomorskie", 53.0666, 19.4071),
    ("Lipno", "kujawsko-pomorskie", 52.8442, 19.1790),
    # mazowieckie
    ("Ostroleka", "mazowieckie", 53.0842, 21.5755),
    ("Ciechanow", "mazowieckie", 52.8818, 20.6106),
    ("Mlawa", "mazowieckie", 53.1128, 20.3849),
    ("Plonsk", "mazowieckie", 52.6238, 20.3755),
    ("Pultusk", "mazowieckie", 52.7024, 21.0846),
    ("Wyszkow", "mazowieckie", 52.5928, 21.4584),
    ("Minsk Maz.", "mazowieckie", 52.1794, 21.5725),
    ("Garwolin", "mazowieckie", 51.8977, 21.6152),
    ("Grojec", "mazowieckie", 51.8648, 20.8673),
    ("Zyrardow", "mazowieckie", 52.0488, 20.4460),
    ("Sochaczew", "mazowieckie", 52.2292, 20.2385),
    ("Ostrow Maz.", "mazowieckie", 52.8023, 21.8950),
    ("Sokolow Podl.", "mazowieckie", 52.4067, 22.2465),
    ("Kozienice", "mazowieckie", 51.5847, 21.5523),
    ("Przysucha", "mazowieckie", 51.3568, 20.6203),
    # lodzkie
    ("Piotrkow Tryb.", "lodzkie", 51.4052, 19.7030),
    ("Tomaszow Maz.", "lodzkie", 51.5313, 20.0084),
    ("Belchatow", "lodzkie", 51.3688, 19.3567),
    ("Radomsko", "lodzkie", 51.0669, 19.4447),
    ("Sieradz", "lodzkie", 51.5956, 18.7303),
    ("Wielun", "lodzkie", 51.2206, 18.5700),
    ("Skierniewice", "lodzkie", 51.9549, 20.1584),
    ("Lowicz", "lodzkie", 52.1057, 19.9447),
    ("Kutno", "lodzkie", 52.2317, 19.3642),
    ("Opoczno", "lodzkie", 51.3765, 20.2869),
    # dolnoslaskie
    ("Glogow", "dolnoslaskie", 51.6636, 16.0845),
    ("Lubin", "dolnoslaskie", 51.4009, 16.2015),
    ("Boleslawiec", "dolnoslaskie", 51.2633, 15.5653),
    ("Zgorzelec", "dolnoslaskie", 51.1494, 15.0084),
    ("Klodzko", "dolnoslaskie", 50.4349, 16.6615),
    ("Swidnica", "dolnoslaskie", 50.8438, 16.4886),
    ("Olesnica", "dolnoslaskie", 51.2131, 17.3831),
    ("Milicz", "dolnoslaskie", 51.5284, 17.2720),
    ("Zabkowice Sl.", "dolnoslaskie", 50.5896, 16.8124),
    ("Luban", "dolnoslaskie", 51.1202, 15.2877),
    # opolskie
    ("Nysa", "opolskie", 50.4738, 17.3344),
    ("Kedzierzyn-Kozle", "opolskie", 50.3498, 18.2261),
    ("Brzeg", "opolskie", 50.8608, 17.4674),
    ("Kluczbork", "opolskie", 50.9728, 18.2182),
    ("Namyslow", "opolskie", 51.0772, 17.7219),
    ("Prudnik", "opolskie", 50.3204, 17.5794),
    # slaskie
    ("Raciborz", "slaskie", 50.0919, 18.2191),
    ("Cieszyn", "slaskie", 49.7495, 18.6331),
    ("Zywiec", "slaskie", 49.6853, 19.1924),
    ("Zawiercie", "slaskie", 50.4877, 19.4167),
    ("Lubliniec", "slaskie", 50.6687, 18.6844),
    ("Klobuck", "slaskie", 50.9036, 18.9369),
    # malopolskie
    ("Nowy Targ", "malopolskie", 49.4775, 20.0323),
    ("Oswiecim", "malopolskie", 50.0344, 19.2104),
    ("Gorlice", "malopolskie", 49.6552, 21.1597),
    ("Limanowa", "malopolskie", 49.7019, 20.4235),
    ("Bochnia", "malopolskie", 49.9691, 20.4303),
    ("Olkusz", "malopolskie", 50.2792, 19.5597),
    ("Miechow", "malopolskie", 50.3578, 20.0326),
    # swietokrzyskie
    ("Sandomierz", "swietokrzyskie", 50.6822, 21.7490),
    ("Ostrowiec Sw.", "swietokrzyskie", 50.9293, 21.3853),
    ("Skarzysko-Kam.", "swietokrzyskie", 51.1131, 20.8716),
    ("Konskie", "swietokrzyskie", 51.1912, 20.4060),
    ("Wloszczowa", "swietokrzyskie", 50.8543, 19.9675),
    ("Busko-Zdroj", "swietokrzyskie", 50.4707, 20.7189),
    ("Jedrzejow", "swietokrzyskie", 50.6394, 20.3046),
    ("Staszow", "swietokrzyskie", 50.5605, 21.1667),
    # podkarpackie
    ("Krosno", "podkarpackie", 49.6887, 21.7706),
    ("Sanok", "podkarpackie", 49.5557, 22.2056),
    ("Ustrzyki Dolne", "podkarpackie", 49.4310, 22.5944),
    ("Jaslo", "podkarpackie", 49.7450, 21.4725),
    ("Mielec", "podkarpackie", 50.2871, 21.4239),
    ("Stalowa Wola", "podkarpackie", 50.5826, 22.0536),
    ("Tarnobrzeg", "podkarpackie", 50.5730, 21.6794),
    ("Debica", "podkarpackie", 50.0517, 21.4119),
    ("Jaroslaw", "podkarpackie", 50.0161, 22.6778),
    ("Lubaczow", "podkarpackie", 50.1592, 23.1219),
    # lubelskie
    ("Biala Podlaska", "lubelskie", 52.0324, 23.1165),
    ("Pulawy", "lubelskie", 51.4165, 21.9694),
    ("Lukow", "lubelskie", 51.9288, 22.3827),
    ("Radzyn Podl.", "lubelskie", 51.7829, 22.6177),
    ("Wlodawa", "lubelskie", 51.5471, 23.5484),
    ("Krasnik", "lubelskie", 50.9235, 22.2266),
    ("Bilgoraj", "lubelskie", 50.5411, 22.7220),
    ("Tomaszow Lub.", "lubelskie", 50.4477, 23.4162),
    ("Hrubieszow", "lubelskie", 50.8050, 23.8925),
    ("Krasnystaw", "lubelskie", 50.9844, 23.1731),
]


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _point_in_poland(lat: float, lon: float) -> bool:
    """Test ray-casting czy punkt (lat, lon) lezy wewnatrz granic Polski."""
    inside = False
    n = len(POLAND_POLYGON)
    j = n - 1
    for i in range(n):
        yi, xi = POLAND_POLYGON[i]
        yj, xj = POLAND_POLYGON[j]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _bearing_dir(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    dlat = lat2 - lat1
    dlon = (lon2 - lon1) * math.cos(math.radians(lat1))
    ang = (math.degrees(math.atan2(dlon, dlat)) + 360.0) % 360.0
    dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return dirs[int((ang + 22.5) // 45) % 8]


def main() -> int:
    eng = get_engine()
    with eng.begin() as conn:
        existing = conn.execute(text(
            "SELECT LocationID, Latitude, Longitude, GridCellID, CityName, Voivodeship "
            "FROM dw.Dim_Lokalizacja"
        )).fetchall()

        pts: list[tuple[float, float, str, str]] = [
            (float(r[1]), float(r[2]), r[4] or "", r[5] or "Polska") for r in existing
        ]
        existing_ids = {r[3] for r in existing}
        n_before = len(existing)
        to_insert: list[dict] = []

        # 1. Dodatkowe miasta powiatowe/regionalne (jesli >= 5 km od istniejacych)
        added_cities = 0
        for city, voiv, lat, lon in EXTRA_CITIES:
            gid = f"PL_{lat:.2f}_{lon:.2f}"
            if gid in existing_ids:
                continue
            if any(_haversine_km(lat, lon, la, lo) < 5.0 for la, lo, _, _ in pts):
                continue
            existing_ids.add(gid)
            pts.append((lat, lon, city, voiv))
            to_insert.append({
                "lat": round(lat, 5), "lon": round(lon, 5), "gid": gid,
                "reg": city, "city": city, "voiv": voiv,
            })
            added_cities += 1

        # 2. Regularna siatka uzupelniajaca w granicach Polski (odstep >= 25 km)
        added_grid = 0
        lat = 49.08
        while lat <= 54.80:
            lon = 14.18
            while lon <= 24.08:
                if _point_in_poland(lat, lon):
                    gid = f"PL_{lat:.2f}_{lon:.2f}"
                    if gid not in existing_ids and all(_haversine_km(lat, lon, la, lo) >= 25.0 for la, lo, _, _ in pts):
                        nearest = min(pts, key=lambda p: _haversine_km(lat, lon, p[0], p[1]))
                        d = _bearing_dir(nearest[0], nearest[1], lat, lon)
                        label = f"{nearest[2]} ({d})"
                        existing_ids.add(gid)
                        pts.append((lat, lon, label, nearest[3]))
                        to_insert.append({
                            "lat": round(lat, 5), "lon": round(lon, 5), "gid": gid,
                            "reg": label, "city": label, "voiv": nearest[3],
                        })
                        added_grid += 1
                lon += 0.50
            lat += 0.34

        if to_insert:
            sql = text("""
                INSERT INTO dw.Dim_Lokalizacja
                    (Latitude, Longitude, GridCellID, RegionName, CityName, Voivodeship, Country, GeoPoint)
                VALUES (:lat, :lon, :gid, :reg, :city, :voiv, N'Polska', geography::Point(:lat, :lon, 4326))
            """)
            for i in range(0, len(to_insert), 200):
                conn.execute(sql, to_insert[i:i + 200])

        # Gorny limit aktywnych lokalizacji (zuzycie limitu Open-Meteo) dla baz z gestsza siatka
        # z wczesniejszych wersji; swieza baza (238) go nie osiaga. Wszystkie miasta zostaja.
        TARGET_ACTIVE = 280
        active_rows = conn.execute(text(
            "SELECT LocationID, CityName FROM dw.Dim_Lokalizacja WHERE IsActive=1 ORDER BY LocationID"
        )).fetchall()
        if len(active_rows) > TARGET_ACTIVE:
            grid_only = [r[0] for r in active_rows if "(" in (r[1] or "")]
            excess = len(active_rows) - TARGET_ACTIVE
            # Rownomiernie wybieramy nadmiarowe punkty siatki do dezaktywacji
            step = max(1, len(grid_only) / excess)
            to_disable = []
            seen_idx = set()
            for k in range(excess):
                idx = min(len(grid_only) - 1, int(k * step))
                while idx in seen_idx and idx + 1 < len(grid_only):
                    idx += 1
                seen_idx.add(idx)
                to_disable.append(int(grid_only[idx]))
            from sqlalchemy import bindparam
            conn.execute(
                text("UPDATE dw.Dim_Lokalizacja SET IsActive=0 WHERE LocationID IN :ids")
                .bindparams(bindparam("ids", expanding=True)),
                {"ids": to_disable},
            )

        total = conn.execute(text("SELECT COUNT(*) FROM dw.Dim_Lokalizacja WHERE IsActive=1")).scalar()

    print(f"seed_dense_grid: przed={n_before}, dodano_miast={added_cities}, "
          f"dodano_siatki={added_grid}, razem_aktywnych={total}")
    return total


if __name__ == "__main__":
    main()
