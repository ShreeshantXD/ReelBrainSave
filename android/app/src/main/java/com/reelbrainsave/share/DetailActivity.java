package com.reelbrainsave.share;

import android.app.Activity;
import android.app.Dialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.util.List;

/** One note: summary, points, frames and transcript. */
public class DetailActivity extends Activity {
    static final String EXTRA_ID = "reel_id";
    private static final long POLL_MS = 4000;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable refresh = this::refresh;
    private Server server;
    private JSONObject reel;
    private boolean resumed;
    private TextView message;
    private Button retry;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_detail);
        server = QueueStore.getServer(this);
        if (server == null) {
            finish();
            return;
        }
        message = findViewById(R.id.detailMessage);
        retry = findViewById(R.id.detailRetry);
        findViewById(R.id.detailBack).setOnClickListener(view -> finish());
        findViewById(R.id.detailOpen).setOnClickListener(view -> openOriginal());
        retry.setOnClickListener(view -> retry());
        View transcript = findViewById(R.id.detailTranscript);
        Button toggle = findViewById(R.id.detailTranscriptToggle);
        toggle.setOnClickListener(view -> {
            boolean open = transcript.getVisibility() != View.VISIBLE;
            transcript.setVisibility(open ? View.VISIBLE : View.GONE);
            toggle.setText(open ? R.string.hide_transcript : R.string.show_transcript);
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        if (server != null) {
            refresh();
        }
    }

    @Override
    protected void onPause() {
        resumed = false;
        handler.removeCallbacks(refresh);
        super.onPause();
    }

    private void refresh() {
        long id = getIntent().getLongExtra(EXTRA_ID, 0);
        Library.load(this, () -> Library.get(server, id), this::show, error -> {
            showMessage(getString(R.string.load_failed, error));
            pollAgain();
        });
    }

    private void pollAgain() {
        handler.removeCallbacks(refresh);
        if (resumed) {
            handler.postDelayed(refresh, POLL_MS);
        }
    }

    private void retry() {
        JSONObject current = reel;
        if (current == null) {
            return;
        }
        retry.setEnabled(false);
        Library.load(this, () -> Library.retry(server, current), this::show, error -> {
            retry.setEnabled(true);
            showMessage(getString(R.string.retry_failed, error));
        });
    }

    private void show(JSONObject fresh) {
        boolean active = Library.isActive(fresh);
        if (active) {
            pollAgain();
        }
        if (reel != null && reel.toString().equals(fresh.toString())) {
            retry.setEnabled(!active);
            return;
        }
        reel = fresh;
        boolean failed = Library.text(reel, "status").equals("error");
        if (active) {
            showMessage(getString(Library.statusLabel(reel)));
        } else if (failed) {
            showMessage(getString(R.string.processing_failed, Library.text(reel, "error")));
        } else {
            message.setVisibility(View.GONE);
        }
        retry.setVisibility(active ? View.GONE : View.VISIBLE);
        retry.setEnabled(true);
        retry.setText(failed ? R.string.try_again : R.string.analyze_again);
        findViewById(R.id.detailOpen).setVisibility(View.VISIBLE);

        String category = Library.text(reel, "category");
        String subcategory = Library.text(reel, "subcategory");
        setText(R.id.detailCategory, subcategory.isEmpty() ? category : category + " / " + subcategory);
        setText(R.id.detailTitle, Library.title(reel));
        setText(R.id.detailCreator, Library.text(reel, "creator"));
        setText(R.id.detailSummary, Library.text(reel, "summary"));
        setList(R.id.detailPointsLabel, R.id.detailPoints, Library.strings(reel, "key_points"));
        setList(R.id.detailActionsLabel, R.id.detailActions, Library.strings(reel, "action_items"));
        List<String> tags = Library.strings(reel, "tags");
        setText(R.id.detailTags, tags.isEmpty() ? "" : "#" + String.join("  #", tags));
        showFrames(Library.strings(reel, "frames"));

        String transcript = Library.text(reel, "transcript");
        ((TextView) findViewById(R.id.detailTranscript)).setText(transcript);
        findViewById(R.id.detailTranscriptToggle).setVisibility(transcript.isEmpty() ? View.GONE : View.VISIBLE);
        if (transcript.isEmpty()) {
            findViewById(R.id.detailTranscript).setVisibility(View.GONE);
        }
    }

    private void showFrames(List<String> frames) {
        LinearLayout row = findViewById(R.id.detailFrames);
        row.removeAllViews();
        findViewById(R.id.detailFramesLabel).setVisibility(frames.isEmpty() ? View.GONE : View.VISIBLE);
        for (int i = 0; i < frames.size(); i++) {
            String url = Library.mediaUrl(server, reel, frames.get(i));
            ImageView image = (ImageView) getLayoutInflater().inflate(R.layout.item_frame, row, false);
            image.setContentDescription(getString(R.string.frame_description, i + 1, frames.size()));
            image.setOnClickListener(view -> zoom(url, image.getContentDescription()));
            Images.load(image, url);
            row.addView(image);
        }
    }

    private void zoom(String url, CharSequence description) {
        Dialog dialog = new Dialog(this, android.R.style.Theme_Black_NoTitleBar_Fullscreen);
        ImageView image = new ImageView(this);
        image.setContentDescription(description);
        image.setOnClickListener(view -> dialog.dismiss());
        Images.load(image, url);
        dialog.setContentView(image);
        dialog.show();
    }

    private void openOriginal() {
        if (reel == null) {
            return;
        }
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(Library.text(reel, "url"))));
        } catch (ActivityNotFoundException exc) {
            Toast.makeText(this, R.string.no_browser, Toast.LENGTH_LONG).show();
        }
    }

    private void showMessage(String text) {
        message.setText(text);
        message.setVisibility(View.VISIBLE);
    }

    private void setText(int id, String text) {
        TextView view = findViewById(id);
        view.setText(text);
        view.setVisibility(text.isEmpty() ? View.GONE : View.VISIBLE);
    }

    private void setList(int labelId, int listId, List<String> items) {
        findViewById(labelId).setVisibility(items.isEmpty() ? View.GONE : View.VISIBLE);
        setText(listId, items.isEmpty() ? "" : "•  " + String.join("\n•  ", items));
    }
}
