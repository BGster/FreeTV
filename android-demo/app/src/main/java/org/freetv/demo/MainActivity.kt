package org.freetv.demo

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.view.Gravity
import android.widget.TextView

class MainActivity : Activity() {
    private lateinit var label: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        label = TextView(this).apply {
            textSize = 28f
            gravity = Gravity.CENTER
            setPadding(48, 48, 48, 48)
        }
        setContentView(label)
        if (intent.hasExtra("stage0_action")) DemoEngine.handle(this, intent)
        render()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.hasExtra("stage0_action")) DemoEngine.handle(this, intent)
        render()
    }

    private fun render() {
        val state = DemoEngine.readState(this)
        val nodes = state.optJSONArray("nodes")
        val lines = mutableListOf("FreeTV Stage 0 Demo", "page: ${state.optString("page", "launcher")}")
        if (nodes != null) {
            for (index in 0 until nodes.length()) {
                val node = nodes.optJSONObject(index) ?: continue
                if (node.optString("id") != "stage0.page") lines.add(node.optString("text"))
            }
        }
        label.text = lines.joinToString("\n")
    }
}
