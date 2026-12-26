package org.freetv.demo

import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.Locale

/** Fixed Stage 0 mock actions. No network, arbitrary intent URI, shell, or real media. */
object DemoEngine {

    @Synchronized
    fun initialState(): JSONObject = JSONObject()
        .put("ok", true)
        .put("package", "org.freetv.demo")
        .put("page", "launcher")
        .put("nodes", JSONArray())
        .put("truncated", false)

    private fun stateFile(context: Context) = File(context.filesDir, "stage0-state.json")

    @Synchronized
    fun readState(context: Context): JSONObject {
        val file = stateFile(context)
        if (!file.exists()) return initialState()
        return runCatching { JSONObject(file.readText()) }.getOrElse { initialState() }
    }

    private fun saveState(context: Context, state: JSONObject) {
        state.put("truncated", false)
        stateFile(context).writeText(state.toString())
    }

    private fun setNodes(state: JSONObject, vararg nodes: Pair<String, String>) {
        val array = JSONArray()
        for ((id, text) in nodes) {
            array.put(JSONObject().put("id", id).put("text", text).put("action", "none"))
        }
        state.put("nodes", array)
    }

    private fun writeResult(context: Context, requestId: String, output: JSONObject) {
        val result = JSONObject().put("request_id", requestId).put("output", output)
        File(context.filesDir, "stage0-result.json").writeText(result.toString())
    }

    private fun error(context: Context, requestId: String, code: String, message: String) {
        val result = JSONObject().put("request_id", requestId).put("error", message).put("error_code", code)
        File(context.filesDir, "stage0-result.json").writeText(result.toString())
    }

    @Synchronized
    fun handle(context: Context, intent: Intent) {
        val requestId = intent.getStringExtra("stage0_request_id") ?: "local-request"
        val action = intent.getStringExtra("stage0_action") ?: return error(context, requestId, "INVALID_ARGUMENT", "missing action")
        val state = readState(context)
        try {
            when (action) {
                "app.launch" -> {
                    val route = intent.getStringExtra("route") ?: "home"
                    if (route != "home" && route != "search") return error(context, requestId, "INVALID_ARGUMENT", "unsupported route")
                    val packageName = "org.freetv.demo"
                    state.put("package", packageName).put("page", route)
                    setNodes(state, "stage0.page" to "page=$route", "stage0.package" to "package=$packageName")
                    saveState(context, state)
                    writeResult(context, requestId, JSONObject()
                        .put("launched", true).put("app_id", "mock_bilibili").put("display_name", "B站 mock")
                        .put("package", packageName).put("foreground", true))
                }
                "media.search_play" -> {
                    val query = intent.getStringExtra("query") ?: ""
                    val provider = intent.getStringExtra("provider") ?: "mock_bilibili"
                    val autoplay = intent.getBooleanExtra("autoplay", true)
                    val selection = if (intent.hasExtra("selection_index")) intent.getIntExtra("selection_index", 0) else null
                    val normalized = query.replace(Regex("\\s+"), "").lowercase(Locale.ROOT)
                    val candidates = JSONArray()
                        .put(JSONObject().put("index", 1).put("title", "${query}：预告").put("year", 2026).put("subtitle", "本地 mock 候选 1"))
                        .put(JSONObject().put("index", 2).put("title", "${query}：正片").put("year", 2026).put("subtitle", "本地 mock 候选 2"))
                    val exact = normalized in setOf("流浪地球", "thewanderingearth")
                    var title: String? = null
                    if (selection != null) {
                        val chosen = candidates.optJSONObject(selection - 1)
                        if (chosen == null || selection !in 1..2) {
                            return error(context, requestId, "NOT_FOUND", "no matching mock candidate")
                        }
                        title = chosen.getString("title")
                    } else if (exact && autoplay) {
                        title = "流浪地球"
                    }
                    state.put("package", "org.freetv.demo").put("page", "search")
                    if (title == null || !autoplay) {
                        setNodes(state, "stage0.page" to "page=search", "stage0.candidates" to "候选 ${candidates.length()} 个")
                        saveState(context, state)
                        writeResult(context, requestId, JSONObject()
                            .put("provider", provider).put("query", query).put("status", "candidates_required").put("candidates", candidates))
                    } else {
                        state.put("page", "playing")
                        setNodes(state, "stage0.page" to "page=playing", "stage0.playback" to title)
                        saveState(context, state)
                        writeResult(context, requestId, JSONObject()
                            .put("provider", provider).put("query", query).put("status", "playing")
                            .put("playback", JSONObject().put("state", "playing").put("title", title).put("position_sec", 0)))
                    }
                }
                "device.set_volume" -> {
                    val volume = intent.getIntExtra("volume", -1)
                    if (volume !in 0..100) return error(context, requestId, "INVALID_ARGUMENT", "invalid volume")
                    val stream = intent.getStringExtra("stream") ?: "media"
                    val streamId = when (stream) {
                        "media" -> AudioManager.STREAM_MUSIC
                        "notification" -> AudioManager.STREAM_NOTIFICATION
                        "alarm" -> AudioManager.STREAM_ALARM
                        else -> return error(context, requestId, "INVALID_ARGUMENT", "invalid stream")
                    }
                    val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
                    val max = audio.getStreamMaxVolume(streamId)
                    val previousRaw = audio.getStreamVolume(streamId)
                    audio.setStreamVolume(streamId, (volume * max + 50) / 100, 0)
                    val previous = if (max == 0) 0 else (previousRaw * 100 + max / 2) / max
                    val current = audio.getStreamVolume(streamId)
                    writeResult(context, requestId, JSONObject()
                        .put("volume", volume).put("previous_volume", previous).put("stream", stream).put("muted", current == 0))
                }
                "ui.notify" -> {
                    val text = intent.getStringExtra("text") ?: ""
                    val kind = intent.getStringExtra("kind") ?: "card"
                    val duration = intent.getIntExtra("duration_ms", 4000)
                    if (text.isEmpty() || kind !in setOf("toast", "card", "log")) {
                        return error(context, requestId, "INVALID_ARGUMENT", "invalid notification")
                    }
                    if (kind != "log") {
                        val toastLength = if (duration > 2500) Toast.LENGTH_LONG else Toast.LENGTH_SHORT
                        Toast.makeText(context, text, toastLength).show()
                    }
                    val existing = state.optJSONArray("nodes") ?: JSONArray()
                    val updated = JSONArray()
                    for (index in 0 until existing.length()) {
                        val node = existing.optJSONObject(index) ?: continue
                        if (node.optString("id") !in setOf("stage0.notification", "stage0.tts")) updated.put(node)
                    }
                    updated.put(JSONObject().put("id", "stage0.notification").put("text", text).put("action", "none"))
                    updated.put(JSONObject().put("id", "stage0.tts").put("text", "duration_ms=$duration").put("action", "none"))
                    state.put("nodes", updated)
                    saveState(context, state)
                    // Stage 0 deliberately uses the documented host-log fallback on Android.
                    writeResult(context, requestId, JSONObject()
                        .put("delivered", true).put("kind", kind).put("spoke", false).put("sink", "host-log")
                        .put("message_id", intent.getStringExtra("message_id") ?: requestId))
                }
                else -> return error(context, requestId, "INVALID_ARGUMENT", "unsupported action")
            }
        } catch (failure: Exception) {
            error(context, requestId, "INTERNAL", failure.message ?: "Demo action failed")
        }
    }
}
