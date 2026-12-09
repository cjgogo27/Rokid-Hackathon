package com.minddial.phone;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Phone side of MindDial.
 *
 * Holds a long poll against the bridge and places the call when a command arrives.
 * The call goes out with ACTION_CALL, which needs CALL_PHONE; if that permission was
 * not granted the app falls back to ACTION_DIAL, which opens the dialer with the
 * number filled in and still needs one tap. Falling back is better than failing
 * silently, and the UI says which path was taken so nobody is misled about what the
 * system actually did.
 *
 * The glasses carry the audio, so the call is routed to the Bluetooth device the
 * glasses are on. Speakerphone is deliberately not forced: it would broadcast a
 * private emergency call out loud.
 */
public final class MainActivity extends Activity {

    private static final String TAG = "MindDialPhone";
    private static final int REQ_CALL = 1001;
    private static final int REQ_BT = 1002;

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newFixedThreadPool(2);
    private final AtomicBoolean polling = new AtomicBoolean(false);
    private final AtomicBoolean running = new AtomicBoolean(false);
    private final List<String> logLines = new ArrayList<>();

    private String server = BuildConfig.DEFAULT_SERVER;
    private TextView statusView;
    private TextView logView;
    private EditText serverInput;
    private Button toggleBtn;
    private String pendingNumber;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        setContentView(buildUi());

        requestPermissions();
        append("服务地址: " + server);
        append("等待启动");
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        running.set(false);
        io.shutdownNow();
    }

    // ----------------------------------------------------------------------- ui

    private View buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#0B0F14"));
        root.setPadding(40, 60, 40, 40);

        TextView title = new TextView(this);
        title.setText("MindDial 手机端");
        title.setTextColor(Color.parseColor("#E6EDF3"));
        title.setTextSize(22f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        root.addView(title);

        TextView sub = new TextView(this);
        sub.setText("接收眼镜的拨号指令并发起呼叫");
        sub.setTextColor(Color.parseColor("#8B98A5"));
        sub.setTextSize(13f);
        sub.setPadding(0, 8, 0, 32);
        root.addView(sub);

        serverInput = new EditText(this);
        serverInput.setText(server);
        serverInput.setTextColor(Color.parseColor("#E6EDF3"));
        serverInput.setHintTextColor(Color.parseColor("#8B98A5"));
        serverInput.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        serverInput.setBackgroundColor(Color.parseColor("#141B23"));
        serverInput.setPadding(24, 24, 24, 24);
        root.addView(serverInput);

        toggleBtn = new Button(this);
        toggleBtn.setText("启动监听");
        toggleBtn.setOnClickListener(v -> toggle());
        LinearLayout.LayoutParams bp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        bp.topMargin = 24;
        toggleBtn.setLayoutParams(bp);
        root.addView(toggleBtn);

        statusView = new TextView(this);
        statusView.setText("未启动");
        statusView.setTextColor(Color.parseColor("#D29922"));
        statusView.setTextSize(15f);
        statusView.setPadding(0, 28, 0, 12);
        root.addView(statusView);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(Color.parseColor("#141B23"));
        LinearLayout.LayoutParams sp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f);
        sp.topMargin = 16;
        scroll.setLayoutParams(sp);

        logView = new TextView(this);
        logView.setTextColor(Color.parseColor("#8B98A5"));
        logView.setTextSize(11.5f);
        logView.setTypeface(Typeface.MONOSPACE);
        logView.setPadding(24, 24, 24, 24);
        logView.setGravity(Gravity.TOP | Gravity.START);
        scroll.addView(logView);
        root.addView(scroll);

        return root;
    }

    private void append(String msg) {
        String line = String.format(Locale.US, "%02d:%02d:%02d  %s",
                java.util.Calendar.getInstance().get(java.util.Calendar.HOUR_OF_DAY),
                java.util.Calendar.getInstance().get(java.util.Calendar.MINUTE),
                java.util.Calendar.getInstance().get(java.util.Calendar.SECOND), msg);
        Log.i(TAG, msg);
        main.post(() -> {
            logLines.add(line);
            if (logLines.size() > 200) logLines.remove(0);
            StringBuilder sb = new StringBuilder();
            for (String s : logLines) sb.append(s).append('\n');
            logView.setText(sb.toString());
        });
    }

    private void setStatus(String text, String color) {
        main.post(() -> {
            statusView.setText(text);
            statusView.setTextColor(Color.parseColor(color));
        });
    }

    // -------------------------------------------------------------- permissions

    private void requestPermissions() {
        List<String> need = new ArrayList<>();
        if (checkSelfPermission(Manifest.permission.CALL_PHONE) != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.CALL_PHONE);
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S
                && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.BLUETOOTH_CONNECT);
        }
        if (!need.isEmpty()) {
            requestPermissions(need.toArray(new String[0]), REQ_CALL);
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        for (int i = 0; i < permissions.length; i++) {
            boolean granted = results[i] == PackageManager.PERMISSION_GRANTED;
            append("权限 " + permissions[i] + (granted ? " 已授予" : " 被拒绝"));
            if (!granted && Manifest.permission.CALL_PHONE.equals(permissions[i])) {
                append("未获 CALL_PHONE，将降级为打开拨号盘（需手动点一下）");
            }
        }
    }

    // -------------------------------------------------------------------- poll

    private void toggle() {
        if (running.get()) {
            running.set(false);
            toggleBtn.setText("启动监听");
            setStatus("已停止", "#8B98A5");
            append("停止监听");
            return;
        }
        server = serverInput.getText().toString().trim();
        while (server.endsWith("/")) server = server.substring(0, server.length() - 1);
        if (!server.startsWith("http")) {
            append("服务地址需以 http 开头");
            return;
        }
        running.set(true);
        toggleBtn.setText("停止监听");
        setStatus("正在连接 " + server, "#D29922");
        append("启动监听 -> " + server);
        io.execute(this::pollLoop);
    }

    private void pollLoop() {
        while (running.get()) {
            try {
                JSONObject reply = getJson(server + "/api/phone/poll?timeout=20");
                JSONObject cmd = reply.optJSONObject("command");
                if (cmd != null) {
                    String number = cmd.optString("number", "");
                    boolean dry = cmd.optBoolean("dryRun", false);
                    append("收到指令: 呼叫 " + number + (dry ? "（演练模式）" : ""));
                    main.post(() -> placeCall(number, dry));
                }
            } catch (Exception e) {
                if (!running.get()) break;
                append("轮询失败: " + e);
                setStatus("连接失败，重试中", "#F85149");
                sleep(2000);
            }
        }
        polling.set(false);
    }

    private void sleep(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    // -------------------------------------------------------------------- call

    private void placeCall(String number, boolean dryRun) {
        if (number == null || number.isEmpty()) {
            append("指令号码为空，忽略");
            return;
        }
        if (dryRun) {
            append("演练模式：不发起真实呼叫");
            setStatus("演练模式，收到 " + number, "#58A6FF");
            ack(number, "dry-run", "dry run, no call placed");
            return;
        }

        boolean canCall = checkSelfPermission(Manifest.permission.CALL_PHONE)
                == PackageManager.PERMISSION_GRANTED;

        try {
            if (canCall) {
                Intent intent = new Intent(Intent.ACTION_CALL, Uri.parse("tel:" + number));
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(intent);
                append("已发起呼叫 " + number);
                setStatus("呼叫中 " + number, "#3FB950");
                routeToGlasses();
                ack(number, "dialing", "ACTION_CALL");
            } else {
                Intent intent = new Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + number));
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(intent);
                append("无 CALL_PHONE 权限，已打开拨号盘 " + number);
                setStatus("需手动确认 " + number, "#D29922");
                ack(number, "dialer-opened", "no CALL_PHONE, fell back to ACTION_DIAL");
            }
        } catch (Exception e) {
            append("呼叫失败: " + e);
            setStatus("呼叫失败", "#F85149");
            ack(number, "failed", String.valueOf(e));
        }
    }

    /** Send call audio to the glasses rather than the phone earpiece. */
    private void routeToGlasses() {
        try {
            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (am == null) return;
            am.setMode(AudioManager.MODE_IN_COMMUNICATION);
            am.startBluetoothSco();
            am.setBluetoothScoOn(true);
            append("音频已路由到蓝牙设备（眼镜）");
        } catch (Exception e) {
            // Routing is a convenience; the call itself already went out.
            append("蓝牙路由失败（不影响呼叫）: " + e);
        }
    }

    private void ack(String number, String status, String detail) {
        io.execute(() -> {
            try {
                JSONObject body = new JSONObject();
                body.put("status", status);
                body.put("number", number);
                body.put("detail", detail);
                postJson(server + "/api/phone/ack", body);
            } catch (Exception e) {
                append("ack 失败: " + e);
            }
        });
    }

    // --------------------------------------------------------------------- http

    private static JSONObject getJson(String url) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(4000);
        c.setReadTimeout(30000);
        c.setRequestMethod("GET");
        try {
            int code = c.getResponseCode();
            InputStream is = code >= 400 ? c.getErrorStream() : c.getInputStream();
            String text = readAll(is);
            if (code >= 400) throw new IllegalStateException("HTTP " + code + " " + text);
            return new JSONObject(text);
        } finally {
            c.disconnect();
        }
    }

    private static JSONObject postJson(String url, JSONObject body) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(4000);
        c.setReadTimeout(8000);
        c.setRequestMethod("POST");
        c.setDoOutput(true);
        c.setRequestProperty("Content-Type", "application/json; charset=utf-8");
        byte[] payload = body.toString().getBytes(StandardCharsets.UTF_8);
        c.setFixedLengthStreamingMode(payload.length);
        try (OutputStream os = c.getOutputStream()) {
            os.write(payload);
        }
        try {
            int code = c.getResponseCode();
            String text = readAll(code >= 400 ? c.getErrorStream() : c.getInputStream());
            if (code >= 400) throw new IllegalStateException("HTTP " + code + " " + text);
            return text.isEmpty() ? new JSONObject() : new JSONObject(text);
        } finally {
            c.disconnect();
        }
    }

    private static String readAll(InputStream is) throws Exception {
        if (is == null) return "";
        StringBuilder sb = new StringBuilder();
        try (BufferedReader r = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8))) {
            String line;
            while ((line = r.readLine()) != null) sb.append(line);
        }
        return sb.toString();
    }
}
