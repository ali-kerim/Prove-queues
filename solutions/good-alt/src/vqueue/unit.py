from dataclasses import dataclass
from typing import Optional

TO_STATION = "to_station"
TO_UNLOAD = "to_unload"


@dataclass
class Unit:
    """Всё, что сервис помнит о машине. Это и есть состояние процессора по ключу unit_uuid."""
    uuid: str
    home: str
    seen: bool = False
    ts: int = 0
    pos: tuple = (0.0, 0.0)
    speed: float = 0.0
    leg: str = TO_STATION
    redirect: Optional[str] = None     # рекомендованная станция на текущий заезд
    at_station: bool = False           # последнее сообщение — «на станции» у целевой станции
    entered_ts: Optional[int] = None   # ts первого сообщения внутри радиуса станции
    occupied_at: Optional[int] = None  # момент занятия станции, пока машина её держит
    served: bool = False               # обслуживание в этом заезде закончено
    armed: bool = True                 # рекомендация в этом заезде ещё не считалась
    seen_unload: bool = False          # была внутри радиуса точки разгрузки

    @property
    def target(self):
        return self.redirect or self.home
