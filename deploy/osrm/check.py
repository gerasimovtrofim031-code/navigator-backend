"""Проверка автомобильного графа по контрольным точкам OSM, долгота перед широтой."""

import json
import sys
from urllib.request import urlopen


def route(base, title, start, end, minimum, maximum, road=None):
    url = f"{base}/route/v1/driving/{start};{end}?radiuses=5;5&steps=true&overview=false&annotations=nodes"
    with urlopen(url, timeout=10) as response:
        data = json.load(response)
    if data["code"] != "Ok" or not data["routes"]:
        raise ValueError(f"{title}: нет маршрута")
    result = data["routes"][0]
    distance = result["distance"]
    leg = result["legs"][0]
    if not minimum <= distance <= maximum:
        raise ValueError(f"{title}: {distance} м вне диапазона {minimum}–{maximum}")
    if road and not any(road in step["name"] for step in leg["steps"]):
        raise ValueError(f"{title}: не найден участок {road}")
    print(f"{title}: {distance} м")
    return leg["annotation"]["nodes"]


def check(base):
    route(base, "Центр", "37.601899,55.766574", "37.606125,55.764190",
          340, 440, "Тверская улица")
    route(base, "ТТК", "37.631510,55.791863", "37.639418,55.792205",
          450, 580, "Третье транспортное кольцо")
    route(base, "МКАД", "37.614340,55.902671", "37.623375,55.900614",
          550, 700, "МКАД")

    # Односторонние съезды: в обратную сторону требуется объезд.
    for title, start, end, upper in [
        ("МКАД, съезд 84 (w8104000)", "37.585871,55.910002", "37.587158,55.909119", 150),
        ("ТТК, съезд (w11293654)", "37.616680,55.793310", "37.616716,55.792925", 90),
    ]:
        route(base, title, start, end, 35, upper)
        route(base, f"{title}, обратно", end, start, upper + 50, 15000)

    # Внешние точки лежат на входящей и выходящей дорогах около перекрёстка.
    for relation, start, end, forbidden in [
        (20400, "37.622635,55.779784", "37.622490,55.779340", (13681898504, 582689237, 277592372)),
        (35776, "37.740922,55.661372", "37.741202,55.662190", (461786082, 300705815, 461786084)),
    ]:
        nodes = route(base, f"Запрет левого поворота r{relation}", start, end, 160, 10000)
        if forbidden in zip(nodes, nodes[1:], nodes[2:]):
            raise ValueError(f"Нарушен запрет r{relation}")


if __name__ == "__main__":
    check(sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:5000")
