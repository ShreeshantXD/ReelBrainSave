package com.reelbrainsave.share;

import android.app.Activity;
import android.content.Intent;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** The Notes tab: search, category chips and a list that refreshes while reels are processing. */
final class LibraryScreen {
    private static final long POLL_MS = 5000;
    private static final long SEARCH_DELAY_MS = 350;

    private final Activity activity;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable refresh = this::refresh;
    private final ReelAdapter adapter = new ReelAdapter();
    private final EditText search;
    private final LinearLayout chips;
    private final TextView message;

    private List<JSONObject> reels = new ArrayList<>();
    private List<String> categories = Collections.emptyList();
    private String category = "";
    private boolean visible;
    private int latestRequest;

    LibraryScreen(Activity activity) {
        this.activity = activity;
        search = activity.findViewById(R.id.librarySearch);
        chips = activity.findViewById(R.id.libraryChips);
        message = activity.findViewById(R.id.libraryMessage);
        ListView list = activity.findViewById(R.id.libraryList);
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent, view, position, id) ->
                activity.startActivity(new Intent(activity, DetailActivity.class).putExtra(DetailActivity.EXTRA_ID, id)));
        activity.findViewById(R.id.libraryRefresh).setOnClickListener(view -> {
            showMessage(activity.getString(R.string.loading));
            refresh();
        });
        search.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence text, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence text, int start, int before, int count) {}

            @Override
            public void afterTextChanged(Editable text) {
                schedule(SEARCH_DELAY_MS);
            }
        });
    }

    void show() {
        visible = true;
        if (reels.isEmpty()) {
            showMessage(activity.getString(R.string.loading));
        }
        refresh();
    }

    void hide() {
        visible = false;
        handler.removeCallbacks(refresh);
    }

    /** Forget the old library after switching to another server. */
    void clear() {
        latestRequest++;
        reels = new ArrayList<>();
        categories = Collections.emptyList();
        category = "";
        chips.removeAllViews();
        adapter.notifyDataSetChanged();
    }

    private void schedule(long delay) {
        handler.removeCallbacks(refresh);
        if (visible) {
            handler.postDelayed(refresh, delay);
        }
    }

    private void refresh() {
        handler.removeCallbacks(refresh);
        Server server = QueueStore.getServer(activity);
        if (server == null) {
            showMessage(activity.getString(R.string.no_server_for_notes));
            return;
        }
        int request = ++latestRequest;
        String query = search.getText().toString().trim();
        String wanted = category;
        Library.load(activity, () -> Library.list(server, wanted, query), result -> {
            if (request != latestRequest) {
                return;
            }
            showReels(result, !query.isEmpty() || !wanted.isEmpty());
        }, error -> {
            if (request == latestRequest) {
                showMessage(activity.getString(R.string.load_failed, error));
                schedule(POLL_MS * 3);
            }
        });
        Library.load(activity, () -> Library.categories(server), result -> {
            if (request == latestRequest && !result.equals(categories)) {
                categories = result;
                renderChips();
            }
        }, error -> { });
    }

    private void showReels(List<JSONObject> result, boolean filtered) {
        // Redrawing only on a real change keeps the scroll position steady while reading.
        if (!result.toString().equals(reels.toString())) {
            reels = result;
            adapter.notifyDataSetChanged();
        }
        if (result.isEmpty()) {
            showMessage(activity.getString(filtered ? R.string.no_matches : R.string.library_empty));
        } else {
            message.setVisibility(View.GONE);
        }
        for (JSONObject reel : result) {
            if (Library.isActive(reel)) {
                schedule(POLL_MS);
                return;
            }
        }
    }

    private void showMessage(String text) {
        message.setText(text);
        message.setVisibility(View.VISIBLE);
    }

    private void renderChips() {
        chips.removeAllViews();
        if (categories.isEmpty()) {
            return;
        }
        addChip(activity.getString(R.string.all_categories), "");
        for (String name : categories) {
            addChip(name, name);
        }
    }

    private void addChip(String label, String value) {
        Button chip = (Button) activity.getLayoutInflater().inflate(R.layout.item_chip, chips, false);
        boolean selected = value.equals(category);
        chip.setText(label);
        chip.setSelected(selected);
        chip.setBackgroundResource(selected ? R.drawable.bg_button_primary : R.drawable.bg_button_secondary);
        chip.setTextColor(activity.getColor(selected ? R.color.white : R.color.ink));
        chip.setOnClickListener(view -> {
            category = value;
            renderChips();
            refresh();
        });
        chips.addView(chip);
    }

    private final class ReelAdapter extends BaseAdapter {
        @Override
        public int getCount() {
            return reels.size();
        }

        @Override
        public JSONObject getItem(int position) {
            return reels.get(position);
        }

        @Override
        public long getItemId(int position) {
            return reels.get(position).optLong("id");
        }

        @Override
        public View getView(int position, View recycled, ViewGroup parent) {
            View row = recycled != null
                    ? recycled
                    : activity.getLayoutInflater().inflate(R.layout.item_reel, parent, false);
            JSONObject reel = getItem(position);
            boolean done = Library.text(reel, "status").equals("done");

            TextView status = row.findViewById(R.id.reelStatus);
            String where = Library.text(reel, "category");
            status.setText(done && !where.isEmpty() ? where : activity.getString(Library.statusLabel(reel)));
            status.setTextColor(activity.getColor(
                    done ? R.color.moss : Library.isActive(reel) ? R.color.amber : R.color.danger));

            ((TextView) row.findViewById(R.id.reelTitle)).setText(Library.title(reel));
            setOptional(row.findViewById(R.id.reelSummary), Library.text(reel, done ? "summary" : "error"));
            List<String> tags = Library.strings(reel, "tags");
            setOptional(row.findViewById(R.id.reelTags), tags.isEmpty() ? "" : "#" + String.join("  #", tags));

            ImageView thumb = row.findViewById(R.id.reelThumb);
            thumb.setVisibility(done ? View.VISIBLE : View.GONE);
            Server server = QueueStore.getServer(activity);
            if (done && server != null) {
                Images.load(thumb, Library.mediaUrl(server, reel, "thumb.jpg"));
            }
            return row;
        }

        private void setOptional(TextView view, String text) {
            view.setText(text);
            view.setVisibility(text.isEmpty() ? View.GONE : View.VISIBLE);
        }
    }
}
