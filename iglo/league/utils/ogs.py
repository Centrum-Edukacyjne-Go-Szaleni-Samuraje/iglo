import re
import time
import requests
from typing import Optional, Dict, Any, Tuple


OGS_PLAYER_URL_REGEX = re.compile(r"https?://(?:www\.)?online-go\.com/(?:player|user/view)/(\d+)/?")


class OGSException(Exception):
    pass


class OGSPlayerNotFoundError(OGSException):
    pass


def fetch_sgf(sgf_url: str, retries: int = 2, delay: float = 1.0) -> str:
    headers = {"User-Agent": "IGLO-League/1.0 (https://iglo.szalenisamuraje.org)"}
    last_status = None
    for attempt in range(retries + 1):
        try:
            response = requests.get(url=sgf_url, headers=headers, timeout=10)
            last_status = response.status_code
            if response.status_code == 200:
                return response.content.decode()
            if response.status_code == 429 and attempt < retries:
                time.sleep(delay * (attempt + 1) * 2)
                continue
        except requests.RequestException:
            if attempt < retries:
                time.sleep(delay)
                continue
            raise OGSException("can not fetch SGF file")
    status_suffix = f" (HTTP {last_status})" if last_status else ""
    raise OGSException(f"can not fetch SGF file{status_suffix}")


def extract_player_id_from_url(value: str) -> Optional[int]:
    match = OGS_PLAYER_URL_REGEX.fullmatch(value.strip())
    if match:
        return int(match.group(1))
    return None


def get_player_data(username: str) -> Dict[str, Any]:
    """
    Get complete player data from OGS by username or profile URL.

    Args:
        username: The OGS username or profile URL to look up

    Returns:
        A dictionary with player data including ID, username, rating, and deviation

    Raises:
        OGSPlayerNotFoundError: If the player cannot be found on OGS
        OGSException: If there's an error communicating with the OGS API
    """
    cleaned = username.strip()
    if not cleaned:
        raise OGSPlayerNotFoundError("Empty OGS username")

    try:
        player_id = extract_player_id_from_url(cleaned)

        if player_id is None:
            response = requests.get(
                "https://online-go.com/api/v1/players",
                params={"username": cleaned},
                timeout=10,
            )
            response.raise_for_status()

            data = response.json()
            results = data.get("results") or []
            if data.get("count", 0) == 0 or not results:
                raise OGSPlayerNotFoundError(f"Player '{cleaned}' not found")

            if len(results) == 1:
                player_id = results[0]["id"]
            else:
                exact_matches = [r for r in results if r.get("username", "").lower() == cleaned.lower()]
                if len(exact_matches) == 1:
                    player_id = exact_matches[0]["id"]
                else:
                    raise OGSException(
                        f"Unexpected result from https://online-go.com/api/v1/players?username={cleaned} :\n{data}"
                    )

        # Now get the detailed player data
        response = requests.get(f"https://online-go.com/api/v1/players/{player_id}", timeout=10)
        if response.status_code == 404:
            raise OGSPlayerNotFoundError(f"Player ID '{player_id}' not found")
        if response.status_code != 200:
            raise OGSException(f"Failed to fetch player details: HTTP {response.status_code}")

        player_data = response.json()

        # Extract the rating information
        result = {
            "id": player_id,
            "username": player_data.get("username") or cleaned,
            "rating": None,
            "deviation": None,
            "profile_url": f"https://online-go.com/player/{player_id}",
        }

        # Get the overall rating (not per-speed ratings)
        if "ratings" in player_data and "overall" in player_data["ratings"]:
            result["rating"] = player_data["ratings"]["overall"].get("rating")
            result["deviation"] = player_data["ratings"]["overall"].get("deviation")

        return result

    except OGSException:
        raise
    except requests.RequestException as e:
        raise OGSException(f"Error communicating with OGS API: {str(e)}")
    except (ValueError, KeyError) as e:
        raise OGSException(f"Invalid response from OGS API: {str(e)}")
