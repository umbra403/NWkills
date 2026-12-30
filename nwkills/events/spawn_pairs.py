"""Which rider a horse was spawned under."""
from typing import Iterable, List, NamedTuple, Optional, Tuple

AGENT_SPAWN_MESSAGE_TYPE = 5
MINIMUM_SPAWN_VALUES = 22
AGENT, OWNER, TROOP, TEAM, POSITION = 1, 2, 3, 4, 20             # places in the values of a spawn message (the peer field is value 0)
COORDINATE_BITS = 17


class AgentSpawn(NamedTuple):
    time_s: float
    agent: int
    has_owner: bool
    troop: int
    team: int
    position: Tuple[int, int, int]

    @property
    def is_horse(self) -> bool:
        return not self.has_owner and self.team == 0


class SpawnPairFinder:
    """A rider and its horse are spawned with the same troop id at (nearly) the same place. When a player spawns, the horse's message directly follows
    the rider's. The agents that are already on the map when the client connects are listed in no useful order; there the position decides."""

    UNORDERED_UNTIL_S = 30.0
    LARGEST_DISTANCE = 500              # rider and horse: up to 350 apart on 850 spawns; two unrelated riders are usually 16,000 or more apart
    LONGEST_DELAY_S = 1.0

    def find(self, packet_records: Iterable[dict]) -> List[Tuple[float, int, int]]:
        """-> [(time, horse agent, rider agent)]."""
        spawns = self._read_spawns(packet_records)
        pairs = []
        for index, horse in enumerate(spawns):
            if horse.is_horse:
                rider = self._rider_of(spawns, index)
                if rider is not None:
                    pairs.append((horse.time_s, horse.agent, rider.agent))
        return pairs

    @staticmethod
    def _read_spawns(packet_records: Iterable[dict]) -> List[AgentSpawn]:
        spawns = []
        for record in packet_records:
            for message_type, values, _widths in record['msgs']:
                if message_type == AGENT_SPAWN_MESSAGE_TYPE and len(values) >= MINIMUM_SPAWN_VALUES and values[AGENT] > 0:
                    mask = (1 << COORDINATE_BITS) - 1
                    position = tuple(values[POSITION] >> (COORDINATE_BITS * axis) & mask for axis in range(3))
                    spawns.append(AgentSpawn(record['t'], values[AGENT] - 1, values[OWNER] > 0, values[TROOP], values[TEAM], position))
        return spawns

    def _rider_of(self, spawns: List[AgentSpawn], horse_index: int) -> Optional[AgentSpawn]:
        horse = spawns[horse_index]
        if horse.time_s >= self.UNORDERED_UNTIL_S and horse_index > 0 and self._fits(horse, spawns[horse_index - 1]):
            return spawns[horse_index - 1]
        candidates = [spawn for spawn in self._spawns_near(spawns, horse_index) if self._fits(horse, spawn)]
        return min(candidates, key=lambda spawn: self._distance(horse, spawn), default=None)

    def _spawns_near(self, spawns: List[AgentSpawn], index: int) -> List[AgentSpawn]:
        first = last = index
        while first > 0 and spawns[index].time_s - spawns[first - 1].time_s <= self.LONGEST_DELAY_S:
            first -= 1
        while last + 1 < len(spawns) and spawns[last + 1].time_s - spawns[index].time_s <= self.LONGEST_DELAY_S:
            last += 1
        return spawns[first:last + 1]

    def _fits(self, horse: AgentSpawn, rider: AgentSpawn) -> bool:
        return (rider.has_owner and rider.troop == horse.troop and abs(horse.time_s - rider.time_s) <= self.LONGEST_DELAY_S
                and self._distance(horse, rider) <= self.LARGEST_DISTANCE)

    @staticmethod
    def _distance(one: AgentSpawn, other: AgentSpawn) -> int:
        return max(abs(a - b) for a, b in zip(one.position, other.position))
