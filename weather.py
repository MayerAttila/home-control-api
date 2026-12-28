"""Open-Meteo adapter for authenticated clients."""
import math


async def lookup(client, action, value):
    if action == "search":
        if not isinstance(value, str) or not 2 <= len(value.strip()) <= 80:
            raise ValueError()
        response = await client.get("https://geocoding-api.open-meteo.com/v1/search",
                                    params={"name": value.strip(), "count": 5, "language": "hu"}, timeout=9)
        response.raise_for_status()
        return [dict(lat=round(row["latitude"], 2), lon=round(row["longitude"], 2),
                     name=row["name"], region=", ".join(filter(None, (row.get("admin1"), row.get("country")))))
                for row in response.json().get("results", [])]
    if isinstance(value, str):
        raise ValueError()
    fields = "temperature_2m,weather_code,is_day,wind_speed_10m,relative_humidity_2m"
    response = await client.get("https://api.open-meteo.com/v1/forecast",
                                params={"latitude": round(value.lat, 2), "longitude": round(value.lon, 2),
                                        "current": fields}, timeout=9)
    response.raise_for_status()
    current = response.json()["current"]
    if not all(math.isfinite(current[k]) for k in fields.split(",")):
        raise ValueError()
    return dict(temp=math.floor(current["temperature_2m"] + .5), code=current["weather_code"],
                day=bool(current["is_day"]), wind=math.floor(current["wind_speed_10m"] + .5),
                humidity=current["relative_humidity_2m"])
