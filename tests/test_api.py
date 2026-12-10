import io
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import create_app, now_ts


class CompanionApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="rss-companion-test-")
        self.profile_dir = Path(self.temp.name) / "perfis"
        self.app = create_app({"TESTING": True, "DATABASE": str(Path(self.temp.name) / "test.sqlite3"), "PROFILE_DIR": str(self.profile_dir), "ALLOWED_ORIGINS": []})
        self.client = self.app.test_client()
        self.alice = self.register("Alice_1", "a-very-long-test-password")
        self.bob = self.register("Bob_22", "another-long-test-password")
        self.stranger = self.register("Other_3", "third-long-test-password")
        self.alice_id = self.alice["user"]["id"]
        self.bob_id = self.bob["user"]["id"]
        self.stranger_id = self.stranger["user"]["id"]
        self.alice_device = "alice-device-0001"
        self.bob_device = "bob-device-00001"
        self.add_device(self.alice, self.alice_device)
        self.add_device(self.bob, self.bob_device)
        request = self.client.post("/api/v1/friends/requests", headers=self.headers(self.alice), json={"username": "Bob_22"})
        self.assertEqual(request.status_code, 201, request.get_json())
        accepted = self.client.post(f"/api/v1/friends/requests/{request.get_json()['request_id']}/accept", headers=self.headers(self.bob))
        self.assertEqual(accepted.status_code, 200, accepted.get_json())

    def tearDown(self):
        self.temp.cleanup()

    def headers(self, account):
        return {"Authorization": f"Bearer {account['token']}"}

    def register(self, username, password):
        response = self.client.post("/api/v1/auth/register", json={
            "username": username,
            "password": password,
            "email": f"{username.lower()}@example.test",
            "game_username": f"rb{username[:16]}",
            "accepted_terms": True,
            "terms_version": "2026-12-05",
        })
        self.assertEqual(response.status_code, 201, response.get_json())
        return response.get_json()

    def add_device(self, account, device_id):
        response = self.client.post(
            "/api/v1/devices",
            headers=self.headers(account),
            json={"device_id": device_id, "public_key": "Q" * 64, "label": "Test device"},
        )
        self.assertEqual(response.status_code, 201, response.get_json())

    def test_bootstrap_admin_uses_unique_site_username_not_display_alias(self):
        account = self.register("DitadormbappeOFC", "admin-test-password-long")
        status = self.client.get("/api/v1/admin/status", headers=self.headers(account)).get_json()
        self.assertTrue(status["is_admin"])
        self.assertFalse(status["is_owner"])

        # A matching display name alone must not grant admin rights.
        updated = self.client.put("/api/v1/me/profile", headers=self.headers(self.alice), json={
            "display_name": "DitadormbappeOFC", "game_username": "rbAlice_1", "position": "GK", "platform": "PC",
        })
        self.assertEqual(updated.status_code, 200)
        ordinary = self.client.get("/api/v1/admin/status", headers=self.headers(self.alice)).get_json()
        self.assertFalse(ordinary["is_admin"])

    def test_direct_friend_chat_sends_and_persists_server_messages_with_access_control(self):
        opened = self.client.post(f"/api/v1/friends/{self.bob_id}/chat", headers=self.headers(self.alice), json={})
        self.assertEqual(opened.status_code, 200, opened.get_json())
        thread_id = opened.get_json()["thread_id"]
        self.assertTrue(opened.get_json()["messaging_enabled"])

        listed_for_bob = self.client.get("/api/v1/chats", headers=self.headers(self.bob)).get_json()["chats"]
        self.assertEqual(listed_for_bob[0]["thread_id"], thread_id)
        self.assertTrue(listed_for_bob[0]["messaging_enabled"])

        sent = self.client.post(f"/api/v1/chats/{thread_id}/messages", headers=self.headers(self.bob), json={"body": "Oi, vamos jogar?"})
        self.assertEqual(sent.status_code, 201, sent.get_json())
        history = self.client.get(f"/api/v1/chats/{thread_id}/messages", headers=self.headers(self.alice))
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.get_json()["messages"][0]["body"], "Oi, vamos jogar?")
        self.assertEqual(history.get_json()["messages"][0]["sender_username"], "Bob_22")

        denied = self.client.get(f"/api/v1/chats/{thread_id}/messages", headers=self.headers(self.stranger))
        self.assertEqual(denied.status_code, 404)
        not_friend = self.client.post(f"/api/v1/friends/{self.stranger_id}/chat", headers=self.headers(self.alice), json={})
        self.assertEqual(not_friend.status_code, 403)
        empty = self.client.post(f"/api/v1/chats/{thread_id}/messages", headers=self.headers(self.alice), json={"body": "   "})
        self.assertEqual(empty.status_code, 400)
        long = self.client.post(f"/api/v1/chats/{thread_id}/messages", headers=self.headers(self.alice), json={"body": "x" * 2001})
        self.assertEqual(long.status_code, 400)
        removed = self.client.delete(f"/api/v1/friends/{self.bob_id}", headers=self.headers(self.alice))
        self.assertEqual(removed.status_code, 200)
        revoked = self.client.get(f"/api/v1/chats/{thread_id}/messages", headers=self.headers(self.bob))
        self.assertEqual(revoked.status_code, 404)

    def test_monthly_top_gk_uses_only_admin_confirmed_saves_and_profile_platform(self):
        admin = self.register("DitadormbappeOFC", "admin-stats-password-long")
        gk = self.register("Keeper_01", "keeper-test-password-long")
        changed = self.client.put("/api/v1/me/profile", headers=self.headers(gk), json={
            "display_name": "Keeper_01", "game_username": "KeeperRoblox1", "position": "GK", "platform": "Mobile", "bio": "",
        })
        self.assertEqual(changed.status_code, 200, changed.get_json())
        body = {"username": "Keeper_01", "season": "2026-12", "saves": 42, "source_note": "Relatórios conferidos da temporada"}
        submitted = self.client.post("/api/v1/admin/top-gk", headers=self.headers(admin), json=body)
        self.assertEqual(submitted.status_code, 201, submitted.get_json())
        board = self.client.get("/api/v1/rankings/top-gk?season=2026-12&platform=Mobile", headers=self.headers(self.alice))
        self.assertEqual(board.status_code, 200)
        self.assertEqual(board.get_json()["entries"][0]["saves"], 42)
        console = self.client.get("/api/v1/rankings/top-gk?season=2026-12&platform=Console", headers=self.headers(self.alice))
        self.assertEqual(console.get_json()["entries"], [])
        denied = self.client.post("/api/v1/admin/top-gk", headers=self.headers(self.alice), json=body)
        self.assertEqual(denied.status_code, 403)

    def test_download_page_and_api_are_served_by_same_flask_app(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Para Windows", page.data)
        self.assertIn(b"Para Android", page.data)
        self.assertIn(b"DOWNLOAD .EXE EM DESENVOLVIMENTO", page.data)
        self.assertIn(b"VERS\xc3\x83O ANDROID DEPOIS", page.data)
        health = self.client.get("/api/v1/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json()["status"], "ok")

    def test_new_profiles_are_json_files_and_server_searchable(self):
        profile_path = self.profile_dir / f"{self.alice_id}.json"
        self.assertTrue(profile_path.exists())
        initial = self.client.get("/api/v1/me/profile", headers=self.headers(self.alice))
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.get_json()["profile"]["display_name"], "Alice_1")
        self.assertNotIn("password_hash", profile_path.read_text(encoding="utf-8"))

        updated = self.client.put(
            "/api/v1/me/profile",
            headers=self.headers(self.alice),
            json={"display_name": "Alice Player", "game_username": "alice_rb", "position": "GK", "platform": "PC", "bio": "Gosto de jogar em equipe"},
        )
        self.assertEqual(updated.status_code, 200, updated.get_json())
        self.assertEqual(updated.get_json()["profile"]["position"], "GK")
        results = self.client.get("/api/v1/profiles?q=alice", headers=self.headers(self.bob)).get_json()["profiles"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["display_name"], "Alice Player")
        detail = self.client.get(f"/api/v1/profiles/{self.alice_id}", headers=self.headers(self.bob))
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn("password_hash", detail.get_json()["profile"])

        rejected = self.client.put("/api/v1/me/profile", headers=self.headers(self.alice), json={"is_admin": True})
        self.assertEqual(rejected.status_code, 400)

    def test_player_and_team_account_types_are_separate_and_team_profile_fields_save(self):
        created = self.client.post("/api/v1/auth/register", json={
            "username": "RiverCity", "password": "a-team-test-password", "email": "rivercity@example.test",
            "game_username": "RiverCityRoblox", "accepted_terms": True, "terms_version": "2026-12-05",
            "role": "team", "team_name": "River City FC",
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        team = created.get_json()
        self.assertEqual(team["user"]["role"], "team")
        self.assertEqual(team["user"]["team_name"], "River City FC")
        profile = self.client.get("/api/v1/me/profile", headers=self.headers(team)).get_json()["profile"]
        self.assertEqual(profile["role"], "team")
        self.assertEqual(profile["team_name"], "River City FC")

        updated = self.client.put("/api/v1/me/profile", headers=self.headers(team), json={
            "team_name": "River City FC", "region": "Pernambuco", "open_positions": ["GK", "Skiller"], "bio": "Time de teste",
        })
        self.assertEqual(updated.status_code, 200, updated.get_json())
        self.assertEqual(updated.get_json()["profile"]["open_positions"], ["GK", "Skiller"])

        wrong_type = self.client.post("/api/v1/auth/login", json={
            "username": "RiverCity", "password": "a-team-test-password", "role": "player",
        })
        self.assertEqual(wrong_type.status_code, 403)
        correct_type = self.client.post("/api/v1/auth/login", json={
            "username": "RiverCity", "password": "a-team-test-password", "role": "team",
        })
        self.assertEqual(correct_type.status_code, 200, correct_type.get_json())

    def test_team_only_transfer_search_offline_queue_and_player_response(self):
        team_response = self.client.post("/api/v1/auth/register", json={
            "username": "NorthStars", "password": "a-team-test-password", "email": "northstars@example.test",
            "game_username": "NorthStarsRB", "accepted_terms": True, "terms_version": "2026-12-05",
            "role": "team", "team_name": "North Stars FC",
        })
        self.assertEqual(team_response.status_code, 201, team_response.get_json())
        team = team_response.get_json()

        # The player's app polling /notifications updates presence, so the invitation is immediate.
        online_before = self.client.get("/api/v1/notifications", headers=self.headers(self.bob)).get_json()
        self.assertEqual(online_before["unread_count"], 0)
        found = self.client.get("/api/v1/transfers/players?q=bob", headers=self.headers(team)).get_json()["players"]
        self.assertEqual(found[0]["user_id"], self.bob_id)
        forbidden_search = self.client.get("/api/v1/transfers/players?q=alice", headers=self.headers(self.alice))
        self.assertEqual(forbidden_search.status_code, 403)
        forbidden_send = self.client.post("/api/v1/transfers/requests", headers=self.headers(self.alice), json={"player_id": self.bob_id})
        self.assertEqual(forbidden_send.status_code, 403)

        sent = self.client.post("/api/v1/transfers/requests", headers=self.headers(team), json={"player_id": self.bob_id, "membership_type": "ofc"})
        self.assertEqual(sent.status_code, 201, sent.get_json())
        self.assertEqual(sent.get_json()["delivery"], "immediate")
        duplicate = self.client.post("/api/v1/transfers/requests", headers=self.headers(team), json={"player_id": self.bob_id, "membership_type": "multi"})
        self.assertEqual(duplicate.status_code, 409)

        # Stranger has never polled, so its invitation remains queued until the next app check-in.
        queued = self.client.post("/api/v1/transfers/requests", headers=self.headers(team), json={"player_id": self.stranger_id, "membership_type": "multi"})
        self.assertEqual(queued.status_code, 201, queued.get_json())
        self.assertEqual(queued.get_json()["delivery"], "queued")
        notices = self.client.get("/api/v1/notifications", headers=self.headers(self.stranger)).get_json()["notifications"]
        self.assertTrue(any(n["kind"] == "transfer_invite" and n["delivered_at"] for n in notices))

        received = self.client.get("/api/v1/notifications", headers=self.headers(self.bob)).get_json()["notifications"]
        invite = next(n for n in received if n["kind"] == "transfer_invite")
        accepted = self.client.post(f"/api/v1/transfers/requests/{invite['transfer_request_id']}/respond", headers=self.headers(self.bob), json={"decision": "accept"})
        self.assertEqual(accepted.status_code, 200, accepted.get_json())
        profile = self.client.get("/api/v1/me/profile", headers=self.headers(self.bob)).get_json()["profile"]
        self.assertIn(team["user"]["id"], profile["team_ids"])
        self.assertIn(team["user"]["id"], profile["ofc_team_ids"])
        team_detail = self.client.get(f"/api/v1/profiles/{team['user']['id']}", headers=self.headers(self.bob)).get_json()["profile"]
        self.assertEqual(team_detail["roster_count"], 1)
        self.assertEqual(team_detail["roster"][0]["user_id"], self.bob_id)
        outgoing = self.client.get("/api/v1/transfers/requests", headers=self.headers(team)).get_json()["requests"]
        self.assertEqual(next(r for r in outgoing if r["request_id"] == sent.get_json()["request_id"])["status"], "accepted")

    def test_profile_edit_accepts_media_stats_theme_and_new_positions(self):
        png = b"\x89PNG\r\n\x1a\n" + b"demo-image-bytes"
        response = self.client.put(
            "/api/v1/me/profile", headers=self.headers(self.alice),
            data={
                "roblox_alias": "Ace Player", "game_username": "AceRoblox", "position": "Finalizador",
                "platform": "PC", "bio": "Atacante", "accent_color": "purple",
                "stats_goals": "22", "stats_assists": "9", "stats_saves": "3",
                "avatar": (io.BytesIO(png), "avatar.png"),
                "banner": (io.BytesIO(png), "banner.png"),
                "proof": (io.BytesIO(png), "proof.png"),
            }, content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        profile = response.get_json()["profile"]
        self.assertEqual(profile["display_name"], "Ace Player")
        self.assertEqual(profile["roblox_alias"], "Ace Player")
        self.assertEqual(profile["position"], "Finalizador")
        self.assertEqual(profile["stats_goals"], 22)
        self.assertEqual(profile["accent_color"], "purple")
        for media in ("avatar_url", "banner_url", "proof_url"):
            image = self.client.get(profile[media], headers=self.headers(self.bob))
            self.assertEqual(image.status_code, 200)
            self.assertTrue(image.data.startswith(b"\x89PNG"))
            image.close()
        missing_proof = self.client.put("/api/v1/me/profile", headers=self.headers(self.alice), json={
            "roblox_alias": "Ace Player", "game_username": "AceRoblox", "position": "GK", "platform": "PC",
            "stats_goals": 25, "stats_assists": 10, "stats_saves": 3,
        })
        self.assertEqual(missing_proof.status_code, 400)

    def test_search_can_separate_players_and_teams_and_expose_roster(self):
        created = self.client.post("/api/v1/auth/register", json={
            "username": "BlueComets", "password": "a-team-test-password", "email": "bluecomets@example.test",
            "game_username": "BlueCometsRB", "accepted_terms": True, "terms_version": "2026-12-05",
            "role": "team", "team_name": "Blue Comets FC",
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        team = created.get_json()
        self.client.put("/api/v1/me/profile", headers=self.headers(team), json={
            "team_name": "Blue Comets FC", "region": "Recife", "open_positions": ["GK", "Skiller"], "bio": "Recrutando",
        })
        teams = self.client.get("/api/v1/profiles?q=blue&type=team", headers=self.headers(self.alice)).get_json()["profiles"]
        self.assertEqual(len(teams), 1)
        self.assertGreaterEqual(teams[0]["team_age_days"], 0)
        self.assertEqual(teams[0]["open_positions"], ["GK", "Skiller"])
        self.assertEqual(teams[0]["roster_count"], 0)
        players = self.client.get("/api/v1/profiles?q=blue&type=player", headers=self.headers(self.alice)).get_json()["profiles"]
        self.assertEqual(players, [])

    def test_fourth_ofc_invitation_becomes_multi_and_player_can_choose_three(self):
        team_accounts = []
        for index in range(4):
            created = self.client.post("/api/v1/auth/register", json={
                "username": f"Team_{index}", "password": "a-team-test-password", "email": f"team{index}@example.test",
                "game_username": f"TeamRoblox{index}", "accepted_terms": True, "terms_version": "2026-12-05",
                "role": "team", "team_name": f"Team Number {index}",
            }, environ_base={"REMOTE_ADDR": f"192.0.2.{20 + index}"})
            self.assertEqual(created.status_code, 201, created.get_json())
            team_accounts.append(created.get_json())
        for index, team in enumerate(team_accounts):
            sent = self.client.post("/api/v1/transfers/requests", headers=self.headers(team), json={"player_id": self.alice_id, "membership_type": "ofc"})
            self.assertEqual(sent.status_code, 201, sent.get_json())
            self.client.post(f"/api/v1/transfers/requests/{sent.get_json()['request_id']}/respond", headers=self.headers(self.alice), json={"decision": "accept"})
        profile = self.client.get("/api/v1/me/profile", headers=self.headers(self.alice)).get_json()["profile"]
        self.assertEqual(sum(team["membership_type"] == "ofc" for team in profile["teams"]), 3)
        self.assertEqual(sum(team["membership_type"] == "multi" for team in profile["teams"]), 1)
        chosen = [team["user_id"] for team in profile["teams"][:2]]
        changed = self.client.put("/api/v1/me/profile", headers=self.headers(self.alice), json={
            "display_name": "Alice_1", "game_username": "rbAlice_1", "position": "GK", "platform": "PC", "ofc_team_ids": chosen,
        })
        self.assertEqual(changed.status_code, 200, changed.get_json())
        self.assertEqual(len(changed.get_json()["profile"]["ofc_team_ids"]), 2)

    def test_legacy_notifications_schema_migrates_without_losing_rows(self):
        legacy_path = Path(self.temp.name) / "legacy.sqlite3"
        legacy_profiles = Path(self.temp.name) / "legacy-profiles"
        create_app({"TESTING": True, "DATABASE": str(legacy_path), "PROFILE_DIR": str(legacy_profiles)})
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute("INSERT INTO notifications(notification_id,user_id,kind,title,body,transfer_request_id,created_at,delivered_at,read_at) VALUES(?,?,?,?,?,?,?,?,?)", ("legacy-notification", self.alice_id, "transfer_invite", "Legacy", "Old notice", "old-transfer", now_ts(), None, None))
            connection.execute("PRAGMA foreign_keys=OFF")
            connection.execute("DROP TABLE email_outbox")
            connection.execute("ALTER TABLE notifications RENAME TO notifications_new")
            connection.execute("CREATE TABLE notifications(notification_id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,kind TEXT NOT NULL,title TEXT NOT NULL,body TEXT NOT NULL,transfer_request_id TEXT,created_at REAL NOT NULL,delivered_at REAL,read_at REAL)")
            connection.execute("INSERT INTO notifications SELECT notification_id,user_id,kind,title,body,transfer_request_id,created_at,delivered_at,read_at FROM notifications_new")
            connection.execute("DROP TABLE notifications_new")
            connection.commit()
        finally:
            connection.close()
        create_app({"TESTING": True, "DATABASE": str(legacy_path), "PROFILE_DIR": str(legacy_profiles)})
        connection = sqlite3.connect(legacy_path)
        try:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(notifications)")}
            self.assertTrue({"friend_request_id", "team_join_request_id", "game_invite_id"}.issubset(columns))
            preserved = connection.execute("SELECT title,body FROM notifications WHERE notification_id='legacy-notification'").fetchone()
            self.assertEqual(preserved, ("Legacy", "Old notice"))
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("email_outbox", tables)
        finally:
            connection.close()

    def test_friend_requests_arrive_in_notifications_and_accept_updates_friend_list(self):
        sent = self.client.post("/api/v1/friends/requests", headers=self.headers(self.alice), json={"username": "Other_3"})
        self.assertEqual(sent.status_code, 201, sent.get_json())
        request_id = sent.get_json()["request_id"]
        wrong_user = self.client.post(f"/api/v1/friends/requests/{request_id}/accept", headers=self.headers(self.bob))
        self.assertEqual(wrong_user.status_code, 404)
        received = self.client.get("/api/v1/notifications", headers=self.headers(self.stranger)).get_json()["notifications"]
        alert = next(row for row in received if row["kind"] == "friend_request")
        self.assertEqual(alert["friend_request_id"], request_id)
        accepted = self.client.post(f"/api/v1/friends/requests/{request_id}/accept", headers=self.headers(self.stranger))
        self.assertEqual(accepted.status_code, 200, accepted.get_json())
        friend_rows = self.client.get("/api/v1/friends", headers=self.headers(self.stranger)).get_json()["friends"]
        self.assertTrue(any(row["id"] == self.alice_id for row in friend_rows))
        not_friend = self.client.post(f"/api/v1/friends/{self.stranger_id}/game-invites", headers=self.headers(self.bob))
        self.assertEqual(not_friend.status_code, 403)
        game_invite = self.client.post(f"/api/v1/friends/{self.stranger_id}/game-invites", headers=self.headers(self.alice))
        self.assertEqual(game_invite.status_code, 201, game_invite.get_json())
        duplicate = self.client.post(f"/api/v1/friends/{self.stranger_id}/game-invites", headers=self.headers(self.alice))
        self.assertEqual(duplicate.status_code, 409)
        unauthorized_response = self.client.post(f"/api/v1/game-invites/{game_invite.get_json()['invite_id']}/respond", headers=self.headers(self.bob), json={"decision": "accept"})
        self.assertEqual(unauthorized_response.status_code, 404)
        game_alerts = self.client.get("/api/v1/notifications", headers=self.headers(self.stranger)).get_json()["notifications"]
        game_alert = next(row for row in game_alerts if row["kind"] == "game_invite")
        self.assertEqual(game_alert["game_invite_id"], game_invite.get_json()["invite_id"])
        game_accepted = self.client.post(f"/api/v1/game-invites/{game_invite.get_json()['invite_id']}/respond", headers=self.headers(self.stranger), json={"decision": "accept"})
        self.assertEqual(game_accepted.status_code, 200, game_accepted.get_json())
        alice_alerts = self.client.get("/api/v1/notifications", headers=self.headers(self.alice)).get_json()["notifications"]
        self.assertTrue(any(row["kind"] == "friend_request_accepted" for row in alice_alerts))
        stranger_alerts = self.client.get("/api/v1/notifications", headers=self.headers(self.stranger)).get_json()["notifications"]
        friend_alert = next(row for row in stranger_alerts if row["friend_request_id"] == request_id)
        self.assertTrue(friend_alert["read"])

    def test_team_join_capacity_trial_chat_and_direct_approval(self):
        created = self.client.post("/api/v1/auth/register", json={
            "username": "RiverTown", "password": "a-team-test-password", "email": "rivertown@example.test",
            "game_username": "RiverTownRB", "accepted_terms": True, "terms_version": "2026-12-05",
            "role": "team", "team_name": "River Town FC",
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        team = created.get_json()
        saved = self.client.put("/api/v1/me/profile", headers=self.headers(team), json={
            "team_name": "River Town FC", "region": "Recife", "open_positions": ["GK"], "roster_limit": 1,
        })
        self.assertEqual(saved.status_code, 200, saved.get_json())
        browse = self.client.get("/api/v1/profiles?type=team", headers=self.headers(self.bob)).get_json()["profiles"]
        self.assertTrue(any(item["user_id"] == team["user"]["id"] for item in browse))
        self.assertEqual(self.client.get("/api/v1/teams/join-requests/mine", headers=self.headers(self.bob)).get_json()["requests"], [])
        request = self.client.post(f"/api/v1/teams/{team['user']['id']}/join-requests", headers=self.headers(self.bob))
        self.assertEqual(request.status_code, 201, request.get_json())
        my_requests = self.client.get("/api/v1/teams/join-requests/mine", headers=self.headers(self.bob)).get_json()["requests"]
        self.assertTrue(any(row["team_id"] == team["user"]["id"] and row["status"] == "pending" for row in my_requests))
        request_id = request.get_json()["request_id"]
        notices = self.client.get("/api/v1/notifications", headers=self.headers(team)).get_json()["notifications"]
        self.assertTrue(any(n["kind"] == "team_join_request" and n["team_join_request_id"] == request_id for n in notices))
        trial = self.client.post(f"/api/v1/teams/join-requests/{request_id}/respond", headers=self.headers(team), json={"decision": "trial"})
        self.assertEqual(trial.status_code, 200, trial.get_json())
        player_chats = self.client.get("/api/v1/chats", headers=self.headers(self.bob)).get_json()["chats"]
        self.assertTrue(any(c["kind"] == "trial" and c["messaging_enabled"] is False for c in player_chats))
        accepted = self.client.post(f"/api/v1/teams/join-requests/{request_id}/respond", headers=self.headers(team), json={"decision": "accept"})
        self.assertEqual(accepted.status_code, 200, accepted.get_json())
        full_team = self.client.get(f"/api/v1/profiles/{team['user']['id']}", headers=self.headers(self.bob)).get_json()["profile"]
        self.assertTrue(full_team["is_full"])
        rejected = self.client.post(f"/api/v1/teams/{team['user']['id']}/join-requests", headers=self.headers(self.stranger))
        self.assertEqual(rejected.status_code, 409)

    def test_owner_admin_tournaments_reports_bans_and_email_outbox(self):
        self.app.config["RSS_OWNER_USERNAME"] = "alice_1"
        status = self.client.get("/api/v1/admin/status", headers=self.headers(self.alice)).get_json()
        self.assertTrue(status["is_owner"])
        self.assertTrue(status["is_admin"])
        forbidden = self.client.post("/api/v1/admin/tournaments", headers=self.headers(self.bob), json={"name": "Sem permissão", "mode": "x1", "has_groups": False})
        self.assertEqual(forbidden.status_code, 403)
        granted = self.client.post("/api/v1/admin/admins", headers=self.headers(self.alice), json={"username": "Other_3"})
        self.assertEqual(granted.status_code, 201, granted.get_json())
        self.assertTrue(self.client.get("/api/v1/admin/status", headers=self.headers(self.stranger)).get_json()["is_admin"])

        x1 = self.client.post("/api/v1/admin/tournaments", headers=self.headers(self.alice), json={
            "name": "Copa X1 Recife", "mode": "x1", "has_groups": True, "group_count": 4,
            "eligibility": "manual", "allowed_usernames": ["Alice_1"],
        })
        self.assertEqual(x1.status_code, 201, x1.get_json())
        alice_tournaments = self.client.get("/api/v1/tournaments", headers=self.headers(self.alice)).get_json()["tournaments"]
        self.assertTrue(any(t["name"] == "Copa X1 Recife" and t["eligible"] for t in alice_tournaments))
        bob_tournaments = self.client.get("/api/v1/tournaments", headers=self.headers(self.bob)).get_json()["tournaments"]
        self.assertTrue(any(t["name"] == "Copa X1 Recife" and not t["eligible"] for t in bob_tournaments))

        report = self.client.post("/api/v1/reports", headers=self.headers(self.bob), json={"target_user_id": self.stranger_id, "category": "conduta", "reason": "Denúncia de teste com detalhes suficientes."})
        self.assertEqual(report.status_code, 201, report.get_json())
        pending = self.client.get("/api/v1/admin/reports", headers=self.headers(self.alice)).get_json()["reports"]
        self.assertTrue(any(r["report_id"] == report.get_json()["report_id"] for r in pending))
        resolved = self.client.post(f"/api/v1/admin/reports/{report.get_json()['report_id']}/resolve", headers=self.headers(self.alice), json={"decision": "ban", "days": 2})
        self.assertEqual(resolved.status_code, 200, resolved.get_json())
        blocked = self.client.get("/api/v1/friends", headers=self.headers(self.stranger))
        self.assertEqual(blocked.status_code, 403)
        pending_emails = self.app.config["DATABASE"]
        import sqlite3
        conn = sqlite3.connect(pending_emails)
        try:
            count = conn.execute("SELECT COUNT(*) FROM email_outbox WHERE status='pending'").fetchone()[0]
            self.assertGreater(count, 0)
        finally:
            conn.close()

    def test_profile_search_requires_login(self):
        self.assertEqual(self.client.get("/api/v1/profiles?q=alice").status_code, 401)

    def test_login_token_logout_and_private_cache_policy(self):
        response = self.client.post("/api/v1/auth/login", json={"username": "ALICE_1", "password": "a-very-long-test-password"})
        self.assertEqual(response.status_code, 200, response.get_json())
        token = response.get_json()["token"]
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        self.assertEqual(self.client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code, 401)

    def test_direct_friend_presence_and_device_discovery(self):
        heartbeat = self.client.post(f"/api/v1/devices/{self.alice_device}/heartbeat", headers=self.headers(self.alice))
        self.assertEqual(heartbeat.status_code, 200)
        friends = self.client.get("/api/v1/friends", headers=self.headers(self.bob)).get_json()["friends"]
        self.assertEqual(friends[0]["username"], "Alice_1")
        self.assertTrue(friends[0]["online"])
        devices = self.client.get(f"/api/v1/friends/{self.alice_id}/devices", headers=self.headers(self.bob))
        self.assertEqual(devices.status_code, 200)
        self.assertEqual(devices.get_json()["devices"][0]["device_id"], self.alice_device)

    def test_encrypted_opaque_offline_message_queue_expiry_and_ack(self):
        ciphertext = "Q" * 512
        queued = self.client.post(
            "/api/v1/p2p/inbox",
            headers=self.headers(self.alice),
            json={"recipient_user_id": self.bob_id, "recipient_device_id": self.bob_device, "sender_device_id": self.alice_device, "message_id": "msg-test-0001", "ciphertext": ciphertext},
        )
        self.assertEqual(queued.status_code, 201, queued.get_json())
        expiry = queued.get_json()["expires_at"]
        from datetime import datetime
        expires_seconds = datetime.fromisoformat(expiry).timestamp()
        self.assertGreater(expires_seconds, now_ts() + 6 * 24 * 60 * 60)
        self.assertLessEqual(expires_seconds, now_ts() + 7 * 24 * 60 * 60 + 2)

        fetched = self.client.get(f"/api/v1/p2p/inbox?device_id={self.bob_device}", headers=self.headers(self.bob))
        self.assertEqual(fetched.status_code, 200)
        rows = fetched.get_json()["messages"]
        self.assertEqual(rows[0]["ciphertext"], ciphertext)
        self.assertEqual(fetched.get_json()["retention_days"], 7)
        ack = self.client.post(f"/api/v1/p2p/inbox/msg-test-0001/ack", headers=self.headers(self.bob), json={"device_id": self.bob_device})
        self.assertEqual(ack.status_code, 200)
        self.assertEqual(self.client.get(f"/api/v1/p2p/inbox?device_id={self.bob_device}", headers=self.headers(self.bob)).get_json()["messages"], [])

    def test_non_friend_cannot_send_or_fetch_another_users_mailbox(self):
        response = self.client.post(
            "/api/v1/p2p/inbox",
            headers=self.headers(self.alice),
            json={"recipient_user_id": self.stranger["user"]["id"], "recipient_device_id": self.bob_device, "sender_device_id": self.alice_device, "message_id": "msg-test-0002", "ciphertext": "Q" * 100},
        )
        self.assertEqual(response.status_code, 403)
        wrong_device = self.client.get(f"/api/v1/p2p/inbox?device_id={self.bob_device}", headers=self.headers(self.alice))
        self.assertEqual(wrong_device.status_code, 403)

    def test_webrtc_signaling_is_friend_only_and_acknowledged(self):
        response = self.client.post(
            "/api/v1/p2p/signals",
            headers=self.headers(self.alice),
            json={"recipient_user_id": self.bob_id, "recipient_device_id": self.bob_device, "sender_device_id": self.alice_device, "kind": "offer", "payload": {"sdp": "test-offer"}},
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        signals = self.client.get(f"/api/v1/p2p/signals?device_id={self.bob_device}", headers=self.headers(self.bob)).get_json()["signals"]
        self.assertEqual(len(signals), 1)
        ack = self.client.post(f"/api/v1/p2p/signals/{signals[0]['signal_id']}/ack", headers=self.headers(self.bob), json={"device_id": self.bob_device})
        self.assertEqual(ack.status_code, 200)

    def test_revoking_device_removes_its_queued_data_and_blocks_access(self):
        response = self.client.delete(f"/api/v1/devices/{self.bob_device}", headers=self.headers(self.bob))
        self.assertEqual(response.status_code, 200)
        fetch = self.client.get(f"/api/v1/p2p/inbox?device_id={self.bob_device}", headers=self.headers(self.bob))
        self.assertEqual(fetch.status_code, 403)

    def test_export_contains_account_metadata_but_no_passwords_or_chat(self):
        response = self.client.get("/api/v1/export", headers=self.headers(self.alice))
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["friends"], ["Bob_22"])
        self.assertNotIn("password", str(body).lower())
        self.assertNotIn("ciphertext", str(body))
        self.assertIn("não fazem parte", body["note"])
        self.assertIn("7 dias", body["note"])

    def test_registration_requires_private_email_roblox_nick_and_current_terms(self):
        base = {"username": "Consent1", "password": "a-long-enough-password", "role": "player"}
        def register_from(ip, **body):
            return self.client.post("/api/v1/auth/register", json=body, environ_base={"REMOTE_ADDR": ip})
        missing_terms = register_from("192.0.2.11", **{
            **base, "email": "consent@example.test", "game_username": "ConsentRoblox",
        })
        self.assertEqual(missing_terms.status_code, 400)
        missing_email = register_from("192.0.2.12", **{
            **base, "game_username": "ConsentRoblox", "accepted_terms": True, "terms_version": "2026-12-05",
        })
        self.assertEqual(missing_email.status_code, 400)
        created = register_from("192.0.2.13", **{
            **base, "email": "consent@example.test", "game_username": "ConsentRoblox",
            "accepted_terms": True, "terms_version": "2026-12-05",
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        created_account = created.get_json()
        public = self.client.get("/api/v1/me/profile", headers=self.headers(created_account)).get_json()["profile"]
        self.assertEqual(public["game_username"], "ConsentRoblox")
        self.assertNotIn("email", public)
        duplicate = register_from("192.0.2.14", **{
            "username": "Consent2", "password": "a-long-enough-password", "email": "consent@example.test",
            "game_username": "OtherRoblox", "accepted_terms": True, "terms_version": "2026-12-05",
        })
        self.assertEqual(duplicate.status_code, 409)

    def test_invalid_registration_and_wrong_password_are_rejected(self):
        bad = self.client.post("/api/v1/auth/register", json={"username": "x", "password": "short"})
        self.assertEqual(bad.status_code, 400)
        wrong = self.client.post("/api/v1/auth/login", json={"username": "Alice_1", "password": "not-the-right-password"})
        self.assertEqual(wrong.status_code, 401)

    def test_account_deletion_requires_reauthentication_and_cascades_user_data(self):
        avatar = self.profile_dir / f"{self.alice_id}-avatar.png"
        avatar.write_bytes(b"test-avatar")
        profile = self.profile_dir / f"{self.alice_id}.json"
        self.assertTrue(profile.exists())

        bad_password = self.client.delete("/api/v1/me/account", headers=self.headers(self.alice), json={
            "password": "not-the-right-password", "confirmation_username": "Alice_1",
        })
        self.assertEqual(bad_password.status_code, 401)
        wrong_name = self.client.delete("/api/v1/me/account", headers=self.headers(self.alice), json={
            "password": "a-very-long-test-password", "confirmation_username": "Bob_22",
        })
        self.assertEqual(wrong_name.status_code, 400)

        deleted = self.client.delete("/api/v1/me/account", headers=self.headers(self.alice), json={
            "password": "a-very-long-test-password", "confirmation_username": "Alice_1",
        })
        self.assertEqual(deleted.status_code, 200, deleted.get_json())
        self.assertFalse(profile.exists())
        self.assertFalse(avatar.exists())
        self.assertEqual(self.client.get("/api/v1/me/profile", headers=self.headers(self.alice)).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/friends", headers=self.headers(self.bob)).get_json()["friends"], [])
        login = self.client.post("/api/v1/auth/login", json={"username": "Alice_1", "password": "a-very-long-test-password"})
        self.assertEqual(login.status_code, 401)

    def test_account_deletion_blocks_admin_accounts_and_requires_login(self):
        admin = self.register("DitadormbappeOFC", "admin-test-password-long")
        denied = self.client.delete("/api/v1/me/account", headers=self.headers(admin), json={
            "password": "admin-test-password-long", "confirmation_username": "DitadormbappeOFC",
        })
        self.assertEqual(denied.status_code, 409)
        no_session = self.client.delete("/api/v1/me/account", json={
            "password": "a-very-long-test-password", "confirmation_username": "Alice_1",
        })
        self.assertEqual(no_session.status_code, 401)


if __name__ == "__main__":
    unittest.main()
