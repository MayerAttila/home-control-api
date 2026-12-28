async function request(base, params) {
  const r = await fetch(base + "?" + new URLSearchParams(params), {
    signal: AbortSignal.timeout(9000),
    redirect: "error",
  });
  if (!r.ok) throw Error("Weather API");
  return r.json();
}
function coords(lat, lon) {
  if (
    !Number.isFinite(lat) ||
    !Number.isFinite(lon) ||
    Math.abs(lat) > 90 ||
    Math.abs(lon) > 180
  )
    throw Error("Invalid location");
  return { lat: +lat.toFixed(2), lon: +lon.toFixed(2) };
}
module.exports = async function weather(action, input, get = request) {
  if (action === "search") {
    if (
      typeof input !== "string" ||
      input.trim().length < 2 ||
      input.length > 80
    )
      throw Error("Invalid query");
    const data = await get("https://geocoding-api.open-meteo.com/v1/search", {
      name: input.trim(),
      count: 5,
      language: "hu",
    });
    return (data.results ?? []).map((p) => ({
      ...coords(p.latitude, p.longitude),
      name: p.name,
      region: [p.admin1, p.country].filter(Boolean).join(", "),
    }));
  }
  if (action !== "current") throw Error("Invalid action");
  const { lat, lon } = coords(input.lat, input.lon);
  const { current: c } = await get("https://api.open-meteo.com/v1/forecast", {
    latitude: lat,
    longitude: lon,
    current:
      "temperature_2m,weather_code,is_day,wind_speed_10m,relative_humidity_2m",
  });
  if (
    ![
      c.temperature_2m,
      c.weather_code,
      c.wind_speed_10m,
      c.relative_humidity_2m,
      c.is_day,
    ].every(Number.isFinite)
  )
    throw Error("Missing observation");
  return {
    temp: Math.round(c.temperature_2m),
    code: c.weather_code,
    day: !!c.is_day,
    wind: Math.round(c.wind_speed_10m),
    humidity: c.relative_humidity_2m,
  };
};
