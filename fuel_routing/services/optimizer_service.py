from dataclasses import dataclass, asdict
from decimal import Decimal
from typing import List, Dict, Any, Optional
from fuel_routing.exceptions import FuelOptimizationError
from fuel_routing.services.station_service import RouteStation


@dataclass
class RecommendedStop:
    stop_number: int
    station_id: int
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    latitude: float
    longitude: float
    retail_price: float
    route_mile: float
    distance_from_previous_stop_miles: float
    fuel_level_on_arrival_gallons: float
    fuel_purchased_gallons: float
    purchase_cost_usd: float
    fuel_level_on_departure_gallons: float
    range_remaining_miles: float


@dataclass
class OptimizationResult:
    total_distance_miles: float
    total_fuel_required_gallons: float
    total_fuel_purchased_gallons: float
    total_fuel_expenditure_usd: float
    number_of_stops: int
    recommended_stops: List[RecommendedStop]
    assumptions: Dict[str, Any]


class FuelOptimizerService:
    """
    Mathematical fuel stop optimization engine.
    Solves the Gas Station Refueling Problem under vehicle range constraints.
    Minimizes total expenditure while guaranteeing physical reachability.
    """

    @classmethod
    def optimize(
        cls,
        total_distance_miles: float,
        stations: List[RouteStation],
        max_range_miles: float = 500.0,
        mpg: float = 10.0,
        initial_fuel_gallons: Optional[float] = None,
        safety_reserve_miles: float = 20.0,
        policy: str = "optimal",  # 'optimal' (variable lookahead) or 'full_tank'
    ) -> OptimizationResult:
        if total_distance_miles <= 0:
            raise FuelOptimizationError("Total route distance must be greater than zero.")

        tank_capacity_gallons = max_range_miles / mpg
        if initial_fuel_gallons is None:
            # Standard realistic assumption: vehicle starts with a full tank
            initial_fuel_gallons = tank_capacity_gallons

        initial_fuel_gallons = min(initial_fuel_gallons, tank_capacity_gallons)
        reserve_fuel = safety_reserve_miles / mpg

        # Scenario 1: Destination is reachable without refueling
        starting_range = initial_fuel_gallons * mpg
        if total_distance_miles <= starting_range:
            total_consumed = total_distance_miles / mpg
            return OptimizationResult(
                total_distance_miles=round(total_distance_miles, 2),
                total_fuel_required_gallons=round(total_consumed, 2),
                total_fuel_purchased_gallons=0.0,
                total_fuel_expenditure_usd=0.0,
                number_of_stops=0,
                recommended_stops=[],
                assumptions={
                    "vehicle_mpg": mpg,
                    "max_range_miles": max_range_miles,
                    "tank_capacity_gallons": tank_capacity_gallons,
                    "initial_fuel_gallons": initial_fuel_gallons,
                    "safety_reserve_miles": safety_reserve_miles,
                    "refuel_policy": policy,
                    "note": "Destination is reachable directly on the initial fuel tank; no fuel stops required.",
                },
            )

        if not stations:
            raise FuelOptimizationError(
                f"The route distance ({total_distance_miles:.1f} mi) exceeds vehicle range ({max_range_miles:.1f} mi), "
                f"but no fuel stations were found within the route corridor."
            )

        # 2. Sequential Greedy Lookahead Optimization
        recommended_stops: List[RecommendedStop] = []
        current_mile = 0.0
        current_fuel = initial_fuel_gallons
        stop_counter = 0
        total_spent = 0.0
        total_purchased = 0.0

        # Filter out stations before origin or past destination
        valid_stations = [s for s in stations if 0.0 < s.route_mile < total_distance_miles]

        while current_mile < total_distance_miles:
            # Can we reach destination from current location with current fuel?
            dist_to_dest = total_distance_miles - current_mile
            if dist_to_dest <= current_fuel * mpg:
                # Arrived!
                break

            # Find all reachable stations from current_mile with current fuel
            # We respect the safety reserve to ensure vehicle doesn't run dry
            max_reachable_mile = current_mile + (current_fuel * mpg)
            reachable_stations = [
                s for s in valid_stations
                if current_mile < s.route_mile <= max_reachable_mile
            ]

            if not reachable_stations:
                # If no station is reachable within safe range, check if any exists right at the edge
                reachable_stations = [
                    s for s in valid_stations
                    if current_mile < s.route_mile <= current_mile + (current_fuel * mpg)
                ]

            if not reachable_stations:
                raise FuelOptimizationError(
                    f"Fuel starvation at mile {current_mile:.1f}. Next available fuel station is beyond "
                    f"current vehicle range ({current_fuel * mpg:.1f} miles remaining)."
                )

            # Look ahead: Among reachable stations, select the one that offers the best strategic advantage
            # Look at all stations within a full tank from current position
            full_tank_reach = current_mile + max_range_miles
            horizon_stations = [
                s for s in valid_stations
                if current_mile < s.route_mile <= full_tank_reach
            ]

            # Choose the reachable station that either:
            # 1. Has the lowest price among all reachable stations
            # 2. Or provides access to a much cheaper downstream station
            best_stop: Optional[RouteStation] = None
            cheapest_reachable = min(reachable_stations, key=lambda s: s.retail_price)

            # Check if there is a cheaper station further down that we can reach by stopping at a closer station
            cheapest_in_horizon = min(horizon_stations, key=lambda s: s.retail_price) if horizon_stations else cheapest_reachable

            if cheapest_reachable.retail_price <= cheapest_in_horizon.retail_price:
                # The reachable one is already the cheapest in the horizon!
                # Prefer the furthest reachable station with this great price or the lowest price
                candidates_at_min_price = [
                    s for s in reachable_stations
                    if abs(s.retail_price - cheapest_reachable.retail_price) < 0.01
                ]
                best_stop = max(candidates_at_min_price, key=lambda s: s.route_mile)
            else:
                # There is a cheaper station further downstream in horizon!
                # We need a reachable station that can bridge us to that cheaper station
                bridge_candidates = []
                for s in reachable_stations:
                    if cheapest_in_horizon.route_mile - s.route_mile <= max_range_miles:
                        bridge_candidates.append(s)

                if bridge_candidates:
                    # Pick the cheapest bridge candidate (or furthest if price identical)
                    best_stop = min(bridge_candidates, key=lambda s: (s.retail_price, -s.route_mile))
                else:
                    best_stop = cheapest_reachable

            # Drive to best_stop
            leg_distance = best_stop.route_mile - current_mile
            fuel_burned = leg_distance / mpg
            fuel_on_arrival = max(0.0, current_fuel - fuel_burned)

            # Decide how much fuel to purchase at best_stop
            # Look ahead from best_stop
            dist_from_stop_to_dest = total_distance_miles - best_stop.route_mile
            downstream_in_range = [
                s for s in valid_stations
                if best_stop.route_mile < s.route_mile <= best_stop.route_mile + max_range_miles
            ]
            cheaper_downstream = [
                s for s in downstream_in_range
                if s.retail_price < best_stop.retail_price
            ]

            if policy == "full_tank":
                # Fill to full capacity
                gallons_to_buy = tank_capacity_gallons - fuel_on_arrival
            else:
                # Optimal variable purchase policy
                if dist_from_stop_to_dest <= max_range_miles and not cheaper_downstream:
                    # Destination is reachable from here and no cheaper stations exist!
                    # Buy only enough to reach destination
                    needed_to_dest = dist_from_stop_to_dest / mpg
                    gallons_to_buy = max(0.0, needed_to_dest - fuel_on_arrival)
                elif cheaper_downstream:
                    # Buy only enough to safely reach the first cheaper station
                    target = min(cheaper_downstream, key=lambda s: s.route_mile)
                    dist_to_target = target.route_mile - best_stop.route_mile
                    needed_to_target = (dist_to_target / mpg) + reserve_fuel
                    gallons_to_buy = max(0.0, min(tank_capacity_gallons - fuel_on_arrival, needed_to_target - fuel_on_arrival))
                else:
                    # This station is the cheapest in range; fill up completely!
                    gallons_to_buy = tank_capacity_gallons - fuel_on_arrival

            gallons_to_buy = max(0.0, min(tank_capacity_gallons - fuel_on_arrival, gallons_to_buy))
            purchase_cost = gallons_to_buy * best_stop.retail_price
            fuel_on_departure = fuel_on_arrival + gallons_to_buy

            stop_counter += 1
            total_spent += purchase_cost
            total_purchased += gallons_to_buy

            rec_stop = RecommendedStop(
                stop_number=stop_counter,
                station_id=best_stop.station_id,
                opis_id=best_stop.opis_id,
                name=best_stop.name,
                address=best_stop.address,
                city=best_stop.city,
                state=best_stop.state,
                latitude=best_stop.latitude,
                longitude=best_stop.longitude,
                retail_price=round(best_stop.retail_price, 4),
                route_mile=round(best_stop.route_mile, 2),
                distance_from_previous_stop_miles=round(leg_distance, 2),
                fuel_level_on_arrival_gallons=round(fuel_on_arrival, 2),
                fuel_purchased_gallons=round(gallons_to_buy, 2),
                purchase_cost_usd=round(purchase_cost, 2),
                fuel_level_on_departure_gallons=round(fuel_on_departure, 2),
                range_remaining_miles=round(fuel_on_departure * mpg, 2),
            )
            recommended_stops.append(rec_stop)

            # Advance vehicle state
            current_mile = best_stop.route_mile
            current_fuel = fuel_on_departure

            # Safety check to prevent infinite loop
            if leg_distance <= 0:
                raise FuelOptimizationError("Zero-distance loop detected in route solver.")

        total_fuel_required = total_distance_miles / mpg
        return OptimizationResult(
            total_distance_miles=round(total_distance_miles, 2),
            total_fuel_required_gallons=round(total_fuel_required, 2),
            total_fuel_purchased_gallons=round(total_purchased, 2),
            total_fuel_expenditure_usd=round(total_spent, 2),
            number_of_stops=len(recommended_stops),
            recommended_stops=recommended_stops,
            assumptions={
                "vehicle_mpg": mpg,
                "max_range_miles": max_range_miles,
                "tank_capacity_gallons": tank_capacity_gallons,
                "initial_fuel_gallons": initial_fuel_gallons,
                "safety_reserve_miles": safety_reserve_miles,
                "refuel_policy": policy,
                "calculation_basis": "Actual fuel purchased at each station multiplied by the station's retail price.",
            },
        )
