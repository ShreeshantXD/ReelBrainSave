package com.reelbrainsave.share;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.graphics.Typeface;
import android.os.Bundle;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;

public class MainActivity extends Activity {
    private static final int BANNER_INFO = 0;
    private static final int BANNER_SUCCESS = 1;
    private static final int BANNER_ERROR = 2;
    private static final int MAX_HISTORY_SHOWN = 12;

    private final AtomicBoolean syncing = new AtomicBoolean(false);

    private Button tabShare;
    private Button tabNotes;
    private ScrollView shareView;
    private WebView libraryView;
    private boolean showingLibrary;

    private EditText serverInput;
    private Button saveButton;
    private Button syncButton;
    private TextView banner;
    private TextView pendingCount;
    private TextView pendingEmpty;
    private LinearLayout pendingList;
    private View historyCard;
    private LinearLayout historyList;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        tabShare = findViewById(R.id.tabShare);
        tabNotes = findViewById(R.id.tabNotes);
        shareView = findViewById(R.id.shareView);
        libraryView = findViewById(R.id.libraryView);
        tabShare.setOnClickListener(view -> showTab(false));
        tabNotes.setOnClickListener(view -> openNotes());
        libraryView.getSettings().setJavaScriptEnabled(true);
        libraryView.getSettings().setDomStorageEnabled(true);
        libraryView.getSettings().setAllowFileAccess(false);
        libraryView.setWebViewClient(new WebViewClient());

        serverInput = findViewById(R.id.serverInput);
        saveButton = findViewById(R.id.saveButton);
        syncButton = findViewById(R.id.syncButton);
        banner = findViewById(R.id.banner);
        pendingCount = findViewById(R.id.pendingCount);
        pendingEmpty = findViewById(R.id.pendingEmpty);
        pendingList = findViewById(R.id.pendingList);
        historyCard = findViewById(R.id.historyCard);
        historyList = findViewById(R.id.historyList);

        serverInput.setText(QueueStore.getServerUrl(this));
        saveButton.setOnClickListener(view -> saveServer());
        serverInput.setOnEditorActionListener((view, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_DONE) {
                saveServer();
                return true;
            }
            return false;
        });
        syncButton.setOnClickListener(view -> syncNow(true));

        handleShareIntent(getIntent());
        setIntent(new Intent(Intent.ACTION_MAIN));
        refreshUi();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleShareIntent(intent);
        setIntent(new Intent(Intent.ACTION_MAIN));
        refreshUi();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshUi();
        if (!QueueStore.getPending(this).isEmpty() && !QueueStore.getServerUrl(this).isEmpty()) {
            syncNow(false);
        }
    }

    @Override
    public void onBackPressed() {
        if (showingLibrary && libraryView.canGoBack()) {
            libraryView.goBack();
        } else if (showingLibrary) {
            showTab(false);
        } else {
            super.onBackPressed();
        }
    }

    private void openNotes() {
        String server = QueueStore.getServerUrl(this);
        if (server.isEmpty()) {
            showBanner(getString(R.string.no_server_for_notes), BANNER_ERROR);
            return;
        }
        showTab(true);
        libraryView.loadUrl(server + "/");
    }

    private void showTab(boolean notes) {
        showingLibrary = notes;
        shareView.setVisibility(notes ? View.GONE : View.VISIBLE);
        libraryView.setVisibility(notes ? View.VISIBLE : View.GONE);
        tabShare.setBackgroundResource(notes ? R.drawable.bg_button_secondary : R.drawable.bg_button_primary);
        tabShare.setTextColor(getColor(notes ? R.color.ink : R.color.white));
        tabNotes.setBackgroundResource(notes ? R.drawable.bg_button_primary : R.drawable.bg_button_secondary);
        tabNotes.setTextColor(getColor(notes ? R.color.white : R.color.ink));
        if (notes) {
            banner.setVisibility(View.GONE);
        }
    }

    private void handleShareIntent(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) {
            return;
        }
        showTab(false);
        CharSequence shared = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
        List<String> urls = LinkParser.extractUrls(shared == null ? null : shared.toString());
        if (urls.isEmpty()) {
            showBanner("No link found in what you shared. Share an Instagram reel or post link.", BANNER_ERROR);
            return;
        }
        int added = QueueStore.enqueue(this, urls);
        if (QueueStore.getServerUrl(this).isEmpty()) {
            showBanner(
                    added > 0
                            ? "Saved on this phone. Enter your laptop server address above, then tap Save."
                            : "Link is already waiting. Enter your laptop server address above, then tap Save.",
                    BANNER_INFO);
            return;
        }
        showBanner(added > 0 ? "Saved. Sending to ReelBrainSave..." : "Already waiting. Trying again...", BANNER_INFO);
        SyncEngine.schedule(this);
        syncNow(false);
    }

    private void saveServer() {
        String normalized = LinkParser.normalizeServerUrl(serverInput.getText().toString());
        if (normalized == null || normalized.isEmpty()) {
            showBanner("Enter a full address like http://192.168.1.20:8765", BANNER_ERROR);
            serverInput.requestFocus();
            return;
        }
        QueueStore.setServerUrl(this, normalized);
        serverInput.setText(normalized);
        hideKeyboard();
        if (QueueStore.getPending(this).isEmpty()) {
            showBanner("Server address saved. Share a reel from Instagram whenever you are ready.", BANNER_SUCCESS);
        } else {
            showBanner("Server address saved. Sending waiting links...", BANNER_INFO);
            SyncEngine.schedule(this);
            syncNow(false);
        }
    }

    private void syncNow(boolean userInitiated) {
        if (!syncing.compareAndSet(false, true)) {
            return;
        }
        List<QueueStore.LinkItem> pending = QueueStore.getPending(this);
        if (pending.isEmpty()) {
            syncing.set(false);
            if (userInitiated) {
                refreshUi();
                showBanner("Nothing waiting to send.", BANNER_INFO);
            }
            return;
        }
        if (QueueStore.getServerUrl(this).isEmpty()) {
            syncing.set(false);
            refreshUi();
            if (userInitiated) {
                showBanner("Add your laptop server address first.", BANNER_ERROR);
            }
            return;
        }
        syncButton.setEnabled(false);
        syncButton.setText(R.string.sending);
        if (userInitiated) {
            showBanner("Sending " + links(pending.size()) + "...", BANNER_INFO);
        }
        final Context appContext = getApplicationContext();
        new Thread(() -> {
            SyncEngine.Result result = SyncEngine.syncNow(appContext);
            if (QueueStore.getPending(appContext).isEmpty()) {
                SyncEngine.cancel(appContext);
            } else {
                SyncEngine.schedule(appContext);
            }
            runOnUiThread(() -> {
                syncing.set(false);
                syncButton.setEnabled(true);
                syncButton.setText(R.string.send_now);
                if (isFinishing() || isDestroyed()) {
                    return;
                }
                refreshUi();
                if (result.remaining == 0 && result.sent > 0 && result.rejected == 0) {
                    showBanner("Sent " + links(result.sent) + " to ReelBrainSave. Notes will appear on your laptop shortly.", BANNER_SUCCESS);
                } else if (result.sent > 0 && result.remaining > 0) {
                    showBanner(
                            "Sent " + links(result.sent) + ". " + links(result.remaining) + " still waiting"
                                    + (result.error != null ? " (" + result.error + ")." : "."),
                            BANNER_INFO);
                } else if (result.rejected > 0 && result.remaining == 0) {
                    showBanner(
                            "Server rejected " + links(result.rejected) + (result.error != null ? ": " + result.error : "."),
                            BANNER_ERROR);
                } else if (result.remaining > 0) {
                    showBanner(
                            "Could not reach the server. " + links(result.remaining)
                                    + " saved on this phone and will retry automatically when your laptop is on."
                                    + (result.error != null ? " (" + result.error + ")" : ""),
                            BANNER_ERROR);
                } else {
                    showBanner("Done.", BANNER_INFO);
                }
            });
        }, "reelbrainsave-sync").start();
    }

    private void refreshUi() {
        List<QueueStore.LinkItem> pending = QueueStore.getPending(this);
        pendingCount.setText(String.valueOf(pending.size()));
        pendingList.removeAllViews();
        if (pending.isEmpty()) {
            pendingEmpty.setVisibility(View.VISIBLE);
        } else {
            pendingEmpty.setVisibility(View.GONE);
            for (QueueStore.LinkItem item : pending) {
                addRow(pendingList, item.url, when(item.timestamp), "PENDING",
                        R.drawable.bg_pill_pending, R.color.amber, null);
            }
        }

        List<QueueStore.LinkItem> history = QueueStore.getHistory(this);
        if (history.isEmpty()) {
            historyCard.setVisibility(View.GONE);
        } else {
            historyCard.setVisibility(View.VISIBLE);
            historyList.removeAllViews();
            int shown = Math.min(history.size(), MAX_HISTORY_SHOWN);
            for (int i = 0; i < shown; i++) {
                QueueStore.LinkItem item = history.get(i);
                addRow(
                        historyList,
                        item.url,
                        when(item.timestamp),
                        item.ok ? "SENT" : "REJECTED",
                        item.ok ? R.drawable.bg_pill_sent : R.drawable.bg_pill_rejected,
                        item.ok ? R.color.moss : R.color.danger,
                        item.ok ? null : item.message);
            }
        }
    }

    private void addRow(LinearLayout parent, String url, String meta, String pillText,
                        int pillBackground, int pillColor, String extra) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.VERTICAL);
        int padding = dp(12);
        row.setPadding(padding, padding, padding, padding);
        row.setBackgroundResource(R.drawable.bg_row);
        LinearLayout.LayoutParams rowParams = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        rowParams.bottomMargin = dp(8);
        row.setLayoutParams(rowParams);

        TextView urlView = new TextView(this);
        urlView.setText(url);
        urlView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13.5f);
        urlView.setTextColor(getColor(R.color.ink));
        urlView.setMaxLines(2);
        urlView.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        row.addView(urlView);

        if (extra != null && !extra.isEmpty()) {
            TextView extraView = new TextView(this);
            extraView.setText(extra);
            extraView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f);
            extraView.setTextColor(getColor(R.color.muted));
            LinearLayout.LayoutParams extraParams = new LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
            extraParams.topMargin = dp(3);
            row.addView(extraView, extraParams);
        }

        LinearLayout bottom = new LinearLayout(this);
        bottom.setOrientation(LinearLayout.HORIZONTAL);
        bottom.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams bottomParams = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        bottomParams.topMargin = dp(6);

        TextView metaView = new TextView(this);
        metaView.setText(meta);
        metaView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.5f);
        metaView.setTextColor(getColor(R.color.muted));
        bottom.addView(metaView, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        TextView pill = new TextView(this);
        pill.setText(pillText);
        pill.setTextSize(TypedValue.COMPLEX_UNIT_SP, 10.5f);
        pill.setTypeface(Typeface.DEFAULT_BOLD);
        pill.setLetterSpacing(0.08f);
        pill.setTextColor(getColor(pillColor));
        pill.setBackgroundResource(pillBackground);
        pill.setPadding(dp(8), dp(3), dp(8), dp(3));
        bottom.addView(pill, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        row.addView(bottom, bottomParams);
        parent.addView(row);
    }

    private void showBanner(String message, int kind) {
        banner.setVisibility(View.VISIBLE);
        banner.setText(message);
        if (kind == BANNER_SUCCESS) {
            banner.setBackgroundResource(R.drawable.bg_banner_success);
            banner.setTextColor(getColor(R.color.moss_dark));
        } else if (kind == BANNER_ERROR) {
            banner.setBackgroundResource(R.drawable.bg_banner_error);
            banner.setTextColor(getColor(R.color.danger));
        } else {
            banner.setBackgroundResource(R.drawable.bg_banner_info);
            banner.setTextColor(getColor(R.color.ink_soft));
        }
    }

    private void hideKeyboard() {
        InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
        if (imm != null) {
            imm.hideSoftInputFromWindow(serverInput.getWindowToken(), 0);
        }
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private static String links(int count) {
        return count + (count == 1 ? " link" : " links");
    }

    private static String when(long timestamp) {
        long diff = Math.max(0, System.currentTimeMillis() - timestamp);
        long minutes = diff / 60_000L;
        if (minutes < 1) {
            return "just now";
        }
        if (minutes < 60) {
            return minutes + " min ago";
        }
        long hours = minutes / 60;
        if (hours < 24) {
            return hours + (hours == 1 ? " hr ago" : " hrs ago");
        }
        return new SimpleDateFormat("MMM d, HH:mm", Locale.getDefault()).format(new Date(timestamp));
    }
}
