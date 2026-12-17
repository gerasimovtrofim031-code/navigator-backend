from typing import NamedTuple

from app.config import settings
from app.models.schemas import GeoPoint, PlaceItem
from app.services.sochi_seed import SOCHI_PLACES


class Catalog(NamedTuple):
    city: str
    city_en: str
    bounds: tuple[float, float, float, float]
    places: list[PlaceItem]


# Координаты объектов OpenStreetMap (© OpenStreetMap contributors).
MOSCOW = Catalog("Москва", "Moscow", (37.30, 55.49, 37.98, 56.02), [
    PlaceItem(
        id="moscow-belorussky-station", title="Белорусский вокзал",
        subtitle="площадь Тверская Застава, 7", category="transport",
        location=GeoPoint(lon=37.581701, lat=55.776371),  # relation/1440812
    ),
    PlaceItem(
        id="moscow-gorky-park", title="Парк Горького",
        subtitle="ул. Крымский Вал, 9", category="park",
        location=GeoPoint(lon=37.600241, lat=55.727094),  # relation/2791365
    ),
    PlaceItem(
        id="moscow-kazansky-station", title="Казанский вокзал",
        subtitle="Комсомольская площадь, 2", category="transport",
        location=GeoPoint(lon=37.656435, lat=55.773530),  # relation/1309225
    ),
    PlaceItem(
        id="moscow-tretyakov-gallery", title="Третьяковская галерея",
        subtitle="Лаврушинский переулок, 10", category="landmark",
        location=GeoPoint(lon=37.620220, lat=55.741361),  # relation/1907261
    ),
    PlaceItem(
        id="moscow-zoo", title="Московский зоопарк",
        subtitle="Большая Грузинская ул., 1, стр. 1 (вход)", category="landmark",
        location=GeoPoint(lon=37.578540, lat=55.761203),  # node/6721893729
    ),
])

SOCHI_OSM_POINTS = {
    "sochi-station": GeoPoint(lon=39.728483, lat=43.591286),  # node/6418280615
    "sochi-seaport": GeoPoint(lon=39.718641, lat=43.581127),  # node/674701123
    "sochi-riviera": GeoPoint(lon=39.715815, lat=43.591734),  # way/26797620
}
SOCHI_TEST_PLACES = [
    place.model_copy(update={"location": SOCHI_OSM_POINTS[place.id]})
    for place in SOCHI_PLACES if place.id in SOCHI_OSM_POINTS
] + [
    PlaceItem(
        id="sochi-arboretum", title="Дендрарий",
        subtitle="Курортный проспект, 74", category="park",
        location=GeoPoint(lon=39.743065, lat=43.572393),  # relation/7993031
    ),
    PlaceItem(
        id="sochi-winter-theatre", title="Зимний театр",
        subtitle="Театральная ул., 2", category="landmark",
        location=GeoPoint(lon=39.730585, lat=43.572356),  # relation/9353455
    ),
    PlaceItem(
        id="sochi-art-museum", title="Сочинский художественный музей",
        subtitle="Курортный проспект, 51", category="landmark",
        location=GeoPoint(lon=39.728462, lat=43.576488),  # way/51416885
    ),
    PlaceItem(
        id="sochi-navaginskaya", title="Навагинская улица",
        subtitle="Пешеходная улица, центр Сочи", category="street",
        location=GeoPoint(lon=39.722767, lat=43.586504),  # way/257728441
    ),
    PlaceItem(
        id="sochi-promenade", title="Приморская набережная",
        subtitle="Приморская улица, Сочи", category="landmark",
        location=GeoPoint(lon=39.724651, lat=43.575078),  # way/51847418
    ),
    PlaceItem(
        id="sochi-kurortny", title="Курортный проспект",
        subtitle="Центральный район, Сочи", category="street",
        location=GeoPoint(lon=39.721022, lat=43.582983),
    ),
]


def active_catalog() -> Catalog:
    if settings.active_region == "moscow":
        return MOSCOW if settings.app_env == "dev" and not settings.simulate_traffic else MOSCOW._replace(places=[])
    bounds = (settings.sochi_min_lon, settings.sochi_min_lat, settings.sochi_max_lon, settings.sochi_max_lat)
    places = SOCHI_TEST_PLACES if settings.app_env == "dev" else SOCHI_PLACES
    return Catalog("Сочи", "Sochi", bounds, places)
