"""Simulated vehicle fleet that generates navigation trips and sends them to telemetry ingest.

Everything it produces is marked `is_simulated: true` and carries the intended ground truth
in `simulation_label`. Geography (destinations, entrances) is real OpenStreetMap data from
`seed/data/destinations.geojson`; origins, routes, GPS tracks and arrivals are invented.
"""
