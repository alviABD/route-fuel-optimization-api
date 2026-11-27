import csv
import json
import os
import re
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction
from fuel_routing.models import CityLocation, FuelStation

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC"
}


def norm_name(text: str) -> str:
    """Normalize city name for uniform lookup."""
    return re.sub(r"[^A-Z0-9]", "", text.upper())


class Command(BaseCommand):
    help = "Loads the authoritative fuel-prices dataset and US cities directory into the SQLite database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--csv-path",
            type=str,
            default="fuel-prices-for-be-assessment.csv",
            help="Path to the fuel prices CSV file.",
        )
        parser.add_argument(
            "--flush",
            action="store_true",
            help="Flush existing records before loading.",
        )

    def handle(self, *args, **options):
        csv_path = Path(options["csv_path"])
        if not csv_path.exists():
            self.stderr.write(self.style.ERROR(f"CSV file not found at: {csv_path}"))
            return

        if options["flush"]:
            self.stdout.write("Flushing existing FuelStation and CityLocation records...")
            FuelStation.objects.all().delete()
            CityLocation.objects.all().delete()

        base_dir = csv_path.resolve().parent

        # 1. Build Comprehensive City Coordinates Lookup
        self.stdout.write(self.style.NOTICE("Building geographical coordinate index for US places..."))
        city_coords = {}
        city_models = []

        # A. US Census Places
        census_places_path = base_dir / "2023_Gaz_place_national.txt"
        if census_places_path.exists():
            with open(census_places_path, encoding="latin1") as f:
                f.readline()
                for line in f:
                    parts = [p.strip() for p in line.split("\t")]
                    if len(parts) >= 12:
                        state, raw_name = parts[0], parts[3]
                        clean = re.sub(
                            r"\s+(city|town|CDP|village|borough|municipality|comunidad|urbana)$",
                            "",
                            raw_name,
                            flags=re.I,
                        ).strip()
                        try:
                            lat = float(parts[10])
                            lon = float(parts[11])
                            city_coords[(norm_name(clean), state)] = (lat, lon)
                        except ValueError:
                            continue

        # B. US Census County Subdivisions (townships, towns)
        census_cousubs_path = base_dir / "2023_Gaz_cousubs_national.txt"
        if census_cousubs_path.exists():
            with open(census_cousubs_path, encoding="latin1") as f:
                f.readline()
                for line in f:
                    parts = [p.strip() for p in line.split("\t")]
                    if len(parts) >= 11:
                        state, raw_name = parts[0], parts[3]
                        clean = re.sub(
                            r"\s+(township|town|charter township|plantation|gore|grant|location|purchase|CCD)$",
                            "",
                            raw_name,
                            flags=re.I,
                        ).strip()
                        k = (norm_name(clean), state)
                        if k not in city_coords:
                            try:
                                lat = float(parts[9])
                                lon = float(parts[10])
                                city_coords[k] = (lat, lon)
                            except ValueError:
                                continue

        # C. SimpleMaps US Cities (with population and display names)
        uscities_path = base_dir / "uscities.csv"
        city_lookup_for_db = {}
        if uscities_path.exists():
            with open(uscities_path, encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    c_name = row["city"].strip()
                    c_state = row["state_id"].strip().upper()
                    k = (norm_name(c_name), c_state)
                    try:
                        lat = float(row["lat"])
                        lon = float(row["lng"])
                        pop = int(float(row["population"])) if row.get("population") else 0
                    except (ValueError, TypeError):
                        continue

                    if k not in city_coords:
                        city_coords[k] = (lat, lon)

                    db_key = (c_name.upper(), c_state)
                    if db_key not in city_lookup_for_db or pop > city_lookup_for_db[db_key].population:
                        city_lookup_for_db[db_key] = CityLocation(
                            name=c_name,
                            state=c_state,
                            state_name=row.get("state_name", "").strip(),
                            latitude=lat,
                            longitude=lon,
                            population=pop,
                        )

        # D. Supplemental geocoded cache for unincorporated highway points
        supp_cache_path = base_dir / "missing_cities_geocoded.json"
        if supp_cache_path.exists():
            with open(supp_cache_path, encoding="utf-8") as f:
                supp_data = json.load(f)
                for key, coords in supp_data.items():
                    c_name, c_state = key.split(",")
                    city_coords[(norm_name(c_name), c_state.strip())] = (coords[0], coords[1])
                    db_key = (c_name.strip().upper(), c_state.strip())
                    if db_key not in city_lookup_for_db:
                        city_lookup_for_db[db_key] = CityLocation(
                            name=c_name.title(),
                            state=c_state.strip(),
                            latitude=coords[0],
                            longitude=coords[1],
                            population=5000,
                        )

        self.stdout.write(f"Populated {len(city_coords)} geographic places in memory.")

        # Persist CityLocation if empty
        if CityLocation.objects.count() == 0 and city_lookup_for_db:
            self.stdout.write("Saving CityLocation records to database for rapid geocoding & fuzzy suggestions...")
            CityLocation.objects.bulk_create(list(city_lookup_for_db.values()), batch_size=2000)
            self.stdout.write(self.style.SUCCESS(f"Saved {len(city_lookup_for_db)} CityLocation records."))

        # 2. Process Fuel Prices Dataset
        self.stdout.write(self.style.NOTICE(f"Parsing fuel prices dataset from: {csv_path}..."))

        existing_opis_ids = set(FuelStation.objects.values_list("opis_id", flat=True))
        stations_to_create = []

        total_rows = 0
        skipped_non_us = 0
        missing_coords = 0
        invalid_prices = 0

        with open(csv_path, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                total_rows += 1
                raw_city = row.get("City", "").strip()
                raw_state = row.get("State", "").strip().upper()
                raw_price = row.get("Retail Price", "").strip()
                opis_id_raw = row.get("OPIS Truckstop ID", "").strip()
                rack_id_raw = row.get("Rack ID", "").strip()
                name = row.get("Truckstop Name", "").strip()
                address = row.get("Address", "").strip()

                try:
                    price = Decimal(raw_price)
                    if price <= Decimal("0.0"):
                        invalid_prices += 1
                        continue
                except Exception:
                    invalid_prices += 1
                    continue

                try:
                    opis_id = int(opis_id_raw)
                except ValueError:
                    continue

                rack_id = int(rack_id_raw) if rack_id_raw.isdigit() else None

                country = "US" if raw_state in US_STATES else "CA"
                if country != "US":
                    skipped_non_us += 1
                    continue

                lookup_key = (norm_name(raw_city), raw_state)
                coords = city_coords.get(lookup_key)

                if not coords:
                    missing_coords += 1
                    continue

                station = FuelStation(
                    opis_id=opis_id,
                    name=name,
                    address=address,
                    city=raw_city,
                    state=raw_state,
                    rack_id=rack_id,
                    retail_price=price,
                    latitude=coords[0],
                    longitude=coords[1],
                    country=country,
                )
                stations_to_create.append(station)

        self.stdout.write(f"Total rows in CSV: {total_rows}")
        self.stdout.write(f"Skipped non-US stations: {skipped_non_us}")
        self.stdout.write(f"Missing coordinates: {missing_coords}")
        self.stdout.write(f"Invalid prices: {invalid_prices}")
        self.stdout.write(f"Prepared US FuelStations: {len(stations_to_create)}")

        # Bulk create in transactions
        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations_to_create, batch_size=1000)

        total_saved = FuelStation.objects.count()
        min_price = FuelStation.objects.filter(country="US").order_by("retail_price").first()
        max_price = FuelStation.objects.filter(country="US").order_by("-retail_price").first()

        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully loaded {total_saved} fuel stations into SQLite db.\n"
                f"Price Range: ${min_price.retail_price}/gal ({min_price.city}, {min_price.state}) "
                f"to ${max_price.retail_price}/gal ({max_price.city}, {max_price.state})"
            )
        )
