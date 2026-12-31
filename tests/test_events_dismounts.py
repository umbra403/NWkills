import unittest
import support
from nwkills.events.dismounts import DismountFinder, MountHistory, NOBODY
from nwkills.events.evidence import OwnerSighting
from nwkills.events.kill_decoder import KillDecoder
from nwkills.events.kill_event import KillEvent
from nwkills.events.ownership import AgentOwnership
from nwkills.events.riders import RiderLinkHistory
from nwkills.events.teams import TeamHistory
from test_events_kills import kill_event, namer

HORSE, RIDER, KILLER, KILLER_HORSE = 5, 8, 10, 11


def mount_history(links, spawns=None, deaths=None):
    return MountHistory(RiderLinkHistory([support.packet_record(time_s, links=[(horse, rider)]) for time_s, horse, rider in links]), spawns or {}, deaths or {})


class MountHistoryTest(unittest.TestCase):
    def test_the_latest_link_names_the_rider(self):
        mounts = mount_history([(40.0, HORSE, RIDER), (60.0, HORSE, NOBODY), (80.0, HORSE, 9)])
        self.assertEqual([mounts.rider_at(HORSE, time_s) for time_s in (30.0, 50.0, 70.0, 90.0)], [None, RIDER, NOBODY, 9])

    def test_an_unknown_horse(self):
        self.assertIsNone(mount_history([]).rider_at(HORSE, 50.0))

    def test_a_horse_is_loose_as_soon_as_its_rider_dies(self):
        mounts = mount_history([(40.0, HORSE, RIDER), (53.0, HORSE, NOBODY)], deaths={RIDER: [50.0]})
        self.assertEqual((mounts.rider_at(HORSE, 49.0), mounts.rider_at(HORSE, 51.0)), (RIDER, NOBODY))

    def test_horse_and_rider_killed_at_the_same_moment(self):
        self.assertEqual(mount_history([(40.0, HORSE, RIDER)], deaths={RIDER: [50.0]}).rider_at(HORSE, 50.0), RIDER)

    def test_a_dismount_message_sent_with_the_death_of_the_horse(self):
        self.assertEqual(mount_history([(40.0, HORSE, RIDER), (49.999, HORSE, NOBODY)]).rider_at(HORSE, 50.0), RIDER)

    def test_agent_numbers_are_reused(self):
        mounts = mount_history([(40.0, HORSE, RIDER)], spawns={RIDER: [40.0, 60.0]})
        self.assertEqual((mounts.rider_at(HORSE, 50.0), mounts.rider_at(HORSE, 70.0)), (RIDER, NOBODY))
        self.assertIsNone(mount_history([(40.0, HORSE, RIDER)], spawns={HORSE: [60.0]}).rider_at(HORSE, 70.0))

    def test_is_mounted_until_the_horse_dies(self):
        mounts = mount_history([(40.0, HORSE, RIDER)], deaths={HORSE: [50.0]})
        self.assertEqual([mounts.is_mounted(RIDER, time_s) for time_s in (45.0, 50.0, 51.0)], [True, True, False])
        self.assertFalse(mounts.is_mounted(9, 45.0))

    def test_saw_spawn(self):
        mounts = mount_history([], spawns={RIDER: [40.0]})
        self.assertEqual((mounts.saw_spawn(RIDER, 50.0), mounts.saw_spawn(RIDER, 30.0), mounts.saw_spawn(9, 50.0)), (True, False, False))


class DismountFinderTest(unittest.TestCase):
    def resolve(self, links=((40.0, HORSE, RIDER), (40.0, KILLER_HORSE, KILLER)), teams=((RIDER, 1), (KILLER, 0)), spawns=None, **changes):
        event = kill_event(**{**dict(time_s=50.0, killer_agent=KILLER, victim_agent=HORSE, victim_slot=-1, victim='(AI)', mode=1, teamkill='yes'), **changes})
        ownership = AgentOwnership([OwnerSighting(1.0, RIDER, 2), OwnerSighting(1.0, KILLER, 1)])
        spawns = {KILLER: [1.0]} if spawns is None else spawns
        DismountFinder(mount_history(links, spawns), ownership, TeamHistory({agent: [(1.0, team)] for agent, team in teams}), namer).apply([event])
        return event

    def test_a_mounted_enemy_kills_a_ridden_horse(self):
        event = self.resolve()
        self.assertEqual((event.mount, event.victim, event.victim_slot, event.killer_mounted, event.teamkill), (KillEvent.RIDDEN, 'P2', 2, True, ''))
        self.assertEqual((event.killer_mount_unknown, event.dismount_team_unknown), (False, False))

    def test_the_horse_of_a_teammate(self):
        self.assertEqual(self.resolve(teams=((RIDER, 1), (KILLER, 1))).teamkill, 'yes')

    def test_an_unknown_team(self):
        event = self.resolve(teams=((RIDER, 1),))
        self.assertEqual((event.teamkill, event.dismount_team_unknown), ('', True))

    def test_a_killer_on_foot(self):
        event = self.resolve(links=((40.0, HORSE, RIDER),))
        self.assertEqual((event.killer_mounted, event.killer_mount_unknown), (False, False))

    def test_a_killer_whose_spawn_was_not_seen(self):
        self.assertTrue(self.resolve(links=((40.0, HORSE, RIDER),), spawns={}).killer_mount_unknown)

    def test_a_loose_horse(self):
        event = self.resolve(links=((40.0, HORSE, NOBODY),))
        self.assertEqual((event.mount, event.victim, event.teamkill), (KillEvent.LOOSE, '(AI)', ''))

    def test_a_horse_nothing_is_known_about(self):
        self.assertEqual(self.resolve(links=()).mount, KillEvent.RIDER_UNKNOWN)

    def test_players_bots_and_killer_less_deaths_are_left_alone(self):
        for changes in (dict(victim_slot=2), dict(mode=2), dict(killer_agent=-1)):
            event = self.resolve(**changes)
            self.assertEqual((event.mount, event.teamkill), (None, 'yes'))


class DecodedDismountTest(unittest.TestCase):
    def test_from_packets_to_dismount(self):
        spawns = [support.spawn_message(RIDER, 2, team=1), support.spawn_message(HORSE, -1, team=0),
                  support.spawn_message(KILLER, 1, team=0), support.spawn_message(KILLER_HORSE, -1, team=0)]
        records = [support.packet_record(40.0, messages=spawns),
                   support.packet_record(60.0, messages=[support.death_message(HORSE, KILLER, 0, mode=1)], agents=[(HORSE, 13, 1)])]
        [event], _slot = KillDecoder(namer).decode(records)
        self.assertEqual((event.killer, event.victim, event.mount, event.killer_mounted, event.teamkill), ('P1', 'P2', KillEvent.RIDDEN, True, ''))


if __name__ == '__main__':
    unittest.main()
