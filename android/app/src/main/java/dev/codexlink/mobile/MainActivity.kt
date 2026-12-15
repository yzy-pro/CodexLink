package dev.codexlink.mobile

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        enableEdgeToEdge()
        setContent {
            val colors = if (isSystemInDarkTheme()) darkColorScheme(
                primary = Color(0xFF8EDBBF), onPrimary = Color(0xFF103C34),
                background = Color(0xFF111916), surface = Color(0xFF1C2724),
                primaryContainer = Color(0xFF16493D), onPrimaryContainer = Color(0xFFDAFFEF)
            ) else lightColorScheme(
                primary = Color(0xFF11634F), onPrimary = Color.White,
                background = Color(0xFFF3F6F4), surface = Color.White,
                primaryContainer = Color(0xFFD2F2E5), onPrimaryContainer = Color(0xFF103F38)
            )
            MaterialTheme(colorScheme = colors) { LinkApp() }
        }
    }
}

@Composable
private fun LinkApp(model: LinkModel = viewModel()) {
    val screen by model.state.collectAsStateWithLifecycle()
    BackHandler(screen.connected || screen.busy) {
        if (screen.chat != null) model.list() else model.disconnect()
    }
    Surface(color = MaterialTheme.colorScheme.background, modifier = Modifier.fillMaxSize()) {
        Column(Modifier.safeDrawingPadding().imePadding().padding(horizontal = 20.dp)) {
            val chat = screen.chat
            when {
                chat != null -> Conversation(screen, chat, model::list, model::loadOlder)
                screen.connected -> Library(screen, model)
                else -> Connect(screen, model::connect)
            }
        }
    }
}

@Composable
private fun Notice(message: String?) {
    if (message != null) {
        Text(message, color = MaterialTheme.colorScheme.error,
            style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(vertical = 10.dp))
    }
}

@Composable
private fun Connect(screen: Screen, connect: (String) -> Unit) {
    var key by remember { mutableStateOf("") }
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(vertical = 32.dp),
        verticalArrangement = Arrangement.Center
    ) {
        Icon(painterResource(R.drawable.ic_link), null, Modifier.size(60.dp), tint = Color.Unspecified)
        Spacer(Modifier.height(20.dp))
        Text("Codex Link", fontSize = 34.sp, fontWeight = FontWeight.Bold)
        Text("在手机上查看电脑里的对话", modifier = Modifier.padding(top = 6.dp, bottom = 30.dp),
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        Surface(shape = RoundedCornerShape(24.dp), modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(20.dp)) {
                Text("连接电脑", fontWeight = FontWeight.Bold, fontSize = 20.sp)
                Text("通过 USB 连接已启动 Bridge 的电脑，并在电脑终端执行：",
                    modifier = Modifier.padding(vertical = 12.dp), style = MaterialTheme.typography.bodyMedium)
                Text("adb reverse tcp:8765 tcp:8765", fontFamily = FontFamily.Monospace,
                    fontSize = 13.sp, color = MaterialTheme.colorScheme.primary)
                Spacer(Modifier.height(22.dp))
                OutlinedTextField(
                    key, { key = it }, label = { Text("设备令牌") },
                    singleLine = true, enabled = !screen.busy, shape = RoundedCornerShape(14.dp),
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    modifier = Modifier.fillMaxWidth()
                )
                Notice(screen.notice)
                Spacer(Modifier.height(16.dp))
                Button(
                    onClick = { connect(key); key = "" }, enabled = !screen.busy && key.isNotBlank(),
                    modifier = Modifier.fillMaxWidth().height(50.dp), shape = RoundedCornerShape(14.dp)
                ) { Text(if (screen.busy) "正在连接…" else "连接并查看对话") }
            }
        }
        Text("只读预览 · 令牌仅保留在内存中，不是模型 API Key。",
            modifier = Modifier.padding(12.dp), style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun ColumnScope.Library(screen: Screen, model: LinkModel) {
    var query by remember { mutableStateOf("") }
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 12.dp)) {
        Icon(painterResource(R.drawable.ic_link), null, Modifier.size(32.dp), tint = Color.Unspecified)
        Text("  Codex Link", fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
        TextButton(onClick = { model.disconnect() }) { Text("断开连接") }
    }
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(vertical = 12.dp)) {
        Text("对话", fontSize = 30.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
        TextButton(onClick = model::list, enabled = !screen.busy) { Text("刷新") }
    }
    OutlinedTextField(
        query, { query = it }, placeholder = { Text("搜索项目或对话") }, singleLine = true,
        shape = RoundedCornerShape(18.dp), modifier = Modifier.fillMaxWidth()
    )
    Notice(screen.notice)
    if (screen.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
    val rows = screen.threads.filter {
        it.title.contains(query.trim(), true) || it.project.contains(query.trim(), true)
    }
    if (rows.isEmpty() && !screen.busy) {
        Text(if (query.isBlank()) "电脑尚未共享对话" else "没有匹配的对话", Modifier.padding(vertical = 32.dp))
    }
    LazyColumn(Modifier.weight(1f), contentPadding = PaddingValues(vertical = 16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        rows.groupBy { it.project }.forEach { (project, threads) ->
            item {
                Text(project.ifBlank { "未分组" } + "   ·   " + threads.size,
                    style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.padding(top = 6.dp))
            }
            items(threads, key = { it.id }) { thread ->
                Surface(onClick = { model.open(thread) }, shape = RoundedCornerShape(18.dp),
                    modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(18.dp)) {
                        Text(thread.title.ifBlank { "无标题对话" }, maxLines = 2,
                            overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.SemiBold)
                        Spacer(Modifier.height(10.dp))
                        Text(thread.statusText(), color = MaterialTheme.colorScheme.primary,
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}

@Composable
private fun ColumnScope.Conversation(screen: Screen, chat: Window, back: () -> Unit, older: () -> Unit) {
    val list = rememberLazyListState()
    Row(Modifier.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        TextButton(onClick = back) { Text("返回") }
        Column(Modifier.weight(1f)) {
            Text(chat.thread.title.ifBlank { "无标题对话" }, maxLines = 1, overflow = TextOverflow.Ellipsis,
                fontWeight = FontWeight.SemiBold)
            Text(chat.thread.statusText(), color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.bodySmall)
        }
        Text("只读", style = MaterialTheme.typography.labelMedium,
            modifier = Modifier.background(MaterialTheme.colorScheme.primaryContainer, RoundedCornerShape(10.dp))
                .padding(10.dp, 5.dp), color = MaterialTheme.colorScheme.onPrimaryContainer)
    }
    HorizontalDivider()
    Notice(screen.notice)
    if (screen.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
    if (!screen.busy && chat.messages.isEmpty()) Text("暂无可见消息", Modifier.padding(top = 30.dp))
    LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = list, reverseLayout = true,
        contentPadding = PaddingValues(vertical = 16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        items(chat.messages.asReversed(), key = { it.id }) { message ->
            val fromUser = message.role == "user"
            Column(Modifier.fillMaxWidth(), horizontalAlignment = if (fromUser) Alignment.End else Alignment.Start) {
                Text(if (fromUser) "你" else "Codex", color = MaterialTheme.colorScheme.primary,
                    style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(6.dp))
                Surface(shape = RoundedCornerShape(18.dp),
                    color = if (fromUser) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surface,
                    modifier = Modifier.widthIn(max = 560.dp)) {
                    Text(message.text, modifier = Modifier.padding(16.dp), lineHeight = 24.sp)
                }
            }
        }
        if (chat.before != null) item {
            TextButton(
                onClick = older, modifier = Modifier.fillMaxWidth(),
                enabled = !screen.loadingHistory && screen.notice == null
            ) {
                Text(when {
                    screen.loadingHistory -> "加载中…"
                    screen.historyError -> "加载失败，点此重试"
                    else -> "加载更早消息"
                })
            }
        }
    }
}
