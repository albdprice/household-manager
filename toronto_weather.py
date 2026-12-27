"""City forecast for Today. Only the live Household launcher contacts Open-Meteo."""
import fcntl
from datetime import datetime
from html import escape
from http.client import HTTPException
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from safeguards import atomic

ZONE = ZoneInfo('America/Toronto')
CACHE = Path('.toronto-weather.json')
FIELDS = ('weather_code', 'temperature_2m_min', 'temperature_2m_max',
          'precipitation_probability_max', 'wind_speed_10m_max')
URL = 'https://api.open-meteo.com/v1/forecast?' + urlencode({
    'latitude': '43.65', 'longitude': '-79.38', 'timezone': 'America/Toronto',
    'forecast_days': 2, 'daily': ','.join(FIELDS),
    'temperature_unit': 'celsius', 'wind_speed_unit': 'kmh',
})
CONDITIONS = {
    0:'Clear', 1:'Mainly clear', 2:'Partly cloudy', 3:'Overcast',
    45:'Fog', 48:'Freezing fog', 51:'Light drizzle', 53:'Drizzle', 55:'Heavy drizzle',
    56:'Freezing drizzle', 57:'Freezing drizzle', 61:'Light rain', 63:'Rain', 65:'Heavy rain',
    66:'Freezing rain', 67:'Heavy freezing rain', 71:'Light snow', 73:'Snow', 75:'Heavy snow',
    77:'Snow grains', 80:'Light showers', 81:'Showers', 82:'Heavy showers',
    85:'Snow showers', 86:'Heavy snow showers', 95:'Thunderstorms', 96:'Thunderstorms with hail',
    99:'Thunderstorms with hail',
}


def read_cache():
    try:
        data = json.loads(CACHE.read_text())
        if isinstance(data, dict) and isinstance(data.get('forecasts'), dict):
            return data
    except (OSError, ValueError):
        pass
    return {'forecasts': {}}


def download():
    with urlopen(URL, timeout=3) as response:
        return json.loads(response.read(32768))['daily']


def valid(row):
    if not isinstance(row, list) or len(row) != len(FIELDS):
        return False
    if any(v is not None and (type(v) not in (float, int) or not -1000 <= v <= 1000) for v in row):
        return False
    code, lo, hi, precip, wind = row
    return (lo is not None and hi is not None and -100 <= lo <= hi <= 70
            and (precip is None or 0 <= precip <= 100) and (wind is None or wind >= 0))


def refresh():
    """Reserve the date before I/O. Even a failed attempt is shared by both launchers."""
    now = datetime.now(ZONE)
    today = str(now.date())
    if read_cache().get('attempt') == today:
        return
    try:
        with CACHE.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            data = read_cache()
            if data.get('attempt') == today:
                return
            data['attempt'] = today
            atomic(CACHE, json.dumps(data).encode())
            daily = download()
            dates = daily['time']
            if not isinstance(dates, list) or not dates or dates[0] != today:
                return
            forecasts = {}
            for i, day in enumerate(dates[:2]):
                if not isinstance(day, str) or not day:
                    continue
                row = [daily[field][i] if isinstance(daily.get(field), list) and len(daily[field]) > i
                       else None for field in FIELDS]
                if valid(row):
                    forecasts[day] = row
            if today in forecasts:
                data.update(forecasts=forecasts, fetched=now.isoformat(timespec='minutes'))
                atomic(CACHE, json.dumps(data).encode())
    except (OSError, ValueError, IndexError, KeyError, TypeError, HTTPException):
        # A failed update never obstructs the diary or presents a different day's weather.
        return


def panel():
    day = str(datetime.now(ZONE).date())
    cache = read_cache()
    row = cache['forecasts'].get(day)
    source = '<a href="https://open-meteo.com/" rel="noreferrer" target="_blank">Open-Meteo</a>'
    title = '<b>Toronto forecast</b>'
    if not valid(row):
        message = ('Unavailable today' if cache.get('attempt') == day else
                   'Open Today in the live app for the forecast')
        return f'<div class="forecast">{title}<span>{message}</span>{source}</div>'
    code, lo, hi, precip, wind = row
    parts = [title, '<strong>'+CONDITIONS.get(code, 'Daily outlook')+'</strong>',
             f'<span>Low {round(lo)}°C · High {round(hi)}°C</span>']
    if precip is not None:
        parts.append(f'<span>Peak precipitation chance {round(precip)}%</span>')
    if wind is not None:
        parts.append(f'<span>Wind up to {round(wind)} km/h</span>')
    try:
        stamp = datetime.fromisoformat(cache['fetched']).astimezone(ZONE)
        prefix = 'Updated ' if str(stamp.date()) == day else 'Earlier forecast · '
        when = prefix + stamp.strftime('%b %d, %H:%M')
    except (TypeError, KeyError, ValueError, OverflowError):
        when = 'Cached forecast'
    parts.append(f'<span class="weather-source">{escape(when)} ET · {source}</span>')
    return '<div class="forecast">' + ''.join(parts) + '</div>'
