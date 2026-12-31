"""Dismounts: a player kills the horse another player is riding."""
import collections
from typing import Callable, DefaultDict, Dict, Iterable, List, Optional, Set

from .kill_builder import TEAM_KILL_MODE
from .kill_event import KillEvent
from .ownership import AgentOwnership
from .riders import RiderLinkHistory
from .teams import TeamHistory

NOBODY = -1


class MountHistory:
    """Who sat on which horse at a moment. The server announces "nobody rides this horse" only about 3 s after a rider died, so the rider's death
    ends the ride. Things that happen at the same moment (a cannonball killing horse and rider) count as still mounted."""

    SAME_MOMENT_S = 0.05
    RESPAWN_AFTER_LINK_S = 0.5
    NO_SPAWN_S = -1e9

    def __init__(self, links: RiderLinkHistory, spawn_times_by_agent: Dict[int, List[float]], death_times_by_agent: Dict[int, List[float]]):
        self._links = links
        self._spawn_times = spawn_times_by_agent
        self._death_times = death_times_by_agent
        self._horses_by_rider: DefaultDict[int, Set[int]] = collections.defaultdict(set)
        for horse in links.horses():
            for _time_s, rider in links.links_of(horse):
                self._horses_by_rider[rider].add(horse)

    def rider_at(self, horse: int, time_s: float) -> Optional[int]:
        """The rider's agent, NOBODY for a loose horse, or None when nothing is known about this horse."""
        if not self._links.knows_horse(horse):
            return None
        spawned_s = max((spawn_s for spawn_s in self._spawn_times.get(horse, ()) if spawn_s <= time_s), default=self.NO_SPAWN_S)
        links = [link for link in self._links.links_of(horse) if spawned_s - self.SAME_MOMENT_S <= link[0] < time_s - self.SAME_MOMENT_S]
        if not links:
            return None
        link_s, rider = links[-1]
        if rider < 0 or self._happened(self._death_times.get(rider, ()), link_s, time_s) or self._happened(
                self._spawn_times.get(rider, ()), link_s + self.RESPAWN_AFTER_LINK_S, time_s):
            return NOBODY
        return rider

    def is_mounted(self, agent: int, time_s: float) -> bool:
        return any(self.rider_at(horse, time_s) == agent and not self._died_since_spawn(horse, time_s) for horse in self._horses_by_rider.get(agent, ()))

    def saw_spawn(self, agent: int, time_s: float) -> bool:
        """False when it is not known what the agent spawned with."""
        return any(spawn_s <= time_s for spawn_s in self._spawn_times.get(agent, ()))

    def _died_since_spawn(self, horse: int, time_s: float) -> bool:
        spawned_s = max((spawn_s for spawn_s in self._spawn_times.get(horse, ()) if spawn_s <= time_s), default=self.NO_SPAWN_S)
        return self._happened(self._death_times.get(horse, ()), spawned_s, time_s)

    def _happened(self, times: Iterable[float], after_s: float, before_s: float) -> bool:
        return any(after_s < moment_s < before_s - self.SAME_MOMENT_S for moment_s in times)


class DismountFinder:
    """Fills in the dead horses among the kill events: was it ridden and by whom, was it the killer's own team, was the killer mounted. A horse is an
    agent without an owner that dies without a blow record (a bot dies with one). Runs last: the score logic must not see the rider as a victim."""

    def __init__(self, mounts: MountHistory, ownership: AgentOwnership, teams: TeamHistory, namer: Callable[[Optional[int], float], object]):
        self._mounts = mounts
        self._ownership = ownership
        self._teams = teams
        self._namer = namer

    def apply(self, events: Iterable[KillEvent]) -> None:
        for event in events:
            if event.victim_slot is not None and event.victim_slot < 0 and event.mode != TEAM_KILL_MODE and event.killer_agent >= 0:
                self._resolve(event)

    def _resolve(self, event: KillEvent) -> None:
        rider = self._mounts.rider_at(event.victim_agent, event.time_s)
        event.teamkill = ''                  # a dead horse does not change the score, so a score change nearby says nothing about it
        if rider is None:
            event.mount = KillEvent.RIDER_UNKNOWN
        elif rider == NOBODY or rider == event.killer_agent:
            event.mount = KillEvent.LOOSE
        else:
            event.mount = KillEvent.RIDDEN
            event.victim_slot = self._ownership.owner_at(rider, event.time_s)
            event.victim = self._namer(event.victim_slot, event.time_s)
            event.killer_mounted = self._mounts.is_mounted(event.killer_agent, event.time_s)
            event.killer_mount_unknown = not event.killer_mounted and not self._mounts.saw_spawn(event.killer_agent, event.time_s)
            killer_team, rider_team = self._teams.team_at(event.killer_agent, event.time_s), self._teams.team_at(rider, event.time_s)
            event.dismount_team_unknown = killer_team is None or rider_team is None
            if not event.dismount_team_unknown and killer_team == rider_team:
                event.teamkill = 'yes'
