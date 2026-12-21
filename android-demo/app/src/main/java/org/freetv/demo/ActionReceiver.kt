package org.freetv.demo

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.widget.Toast

class ActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        DemoEngine.handle(context, intent)
        if (intent.getStringExtra("stage0_action") == "ui.notify") {
            val text = intent.getStringExtra("text") ?: return
            val kind = intent.getStringExtra("kind") ?: "toast"
            if (kind != "log") Toast.makeText(context, text, Toast.LENGTH_LONG).show()
        }
    }
}
