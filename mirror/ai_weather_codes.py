"""Coarse spoken weather labels for Open-Meteo's WMO interpretation codes."""

def conditions(code):
    if code == 0:
        return "clear"
    if code in (1, 2, 3):
        return ("mainly clear", "partly cloudy", "overcast")[code - 1]
    if code in (45, 48):
        return "fog"
    if code in (51, 53, 55, 56, 57):
        return "drizzle"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code in (95, 96, 99):
        return "thunderstorms"
    return "unknown conditions"
