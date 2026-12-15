import ael.change
import ael.ref

change.Change("remove_bot_direct_db") {
    base = "master"
    title = "Remove the bot's direct MariaDB connection"
    statement = "bot.py still imports mysql.connector; mass_mute uses it to create and write mute_logs."
    rationale = "It was a fallback for when the Rust bridge did not work. The bridge now carries all other DB access, so the fallback is no longer needed and is treated as debt."
    waivers = [
        change.Waiver {
            rule = "arch/forbidden-dep"
            scope = [ref.component("bot_process")]
            reason = "bot.py (get_db_connection) and mass_mute (create_table_if_not_exists, save_log_to_db) still use mysql.connector. Remove this file once mute_logs goes through the bridge."
        }
    ]
}
