package com.reelbrainsave.share;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** Tiny SharedPreferences-backed queue so shared links survive an offline server and app restarts. */
public final class QueueStore {
    private static final String PREFS = "reelbrainsave_share";
    private static final String KEY_SERVER = "server_url";
    private static final String KEY_PENDING = "pending";
    private static final String KEY_HISTORY = "history";
    private static final int MAX_HISTORY = 25;

    private QueueStore() {}

    public static final class LinkItem {
        public final String url;
        public final long timestamp;
        public final boolean ok;
        public final String message;

        public LinkItem(String url, long timestamp, boolean ok, String message) {
            this.url = url;
            this.timestamp = timestamp;
            this.ok = ok;
            this.message = message == null ? "" : message;
        }
    }

    private static SharedPreferences prefs(Context context) {
        return context.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    public static synchronized String getServerUrl(Context context) {
        return prefs(context).getString(KEY_SERVER, "");
    }

    /** The saved server, or null when none is set. */
    public static Server getServer(Context context) {
        return Server.parse(getServerUrl(context));
    }

    public static synchronized void setServer(Context context, Server server) {
        prefs(context).edit().putString(KEY_SERVER, server.encode()).commit();
    }

    /** Adds new links to the front of the pending queue and returns how many were added. */
    public static synchronized int enqueue(Context context, List<String> urls) {
        SharedPreferences prefs = prefs(context);
        List<LinkItem> pending = readItems(prefs.getString(KEY_PENDING, "[]"));
        Set<String> known = new HashSet<>();
        for (LinkItem item : pending) {
            known.add(item.url);
        }
        long now = System.currentTimeMillis();
        List<LinkItem> fresh = new ArrayList<>();
        for (String raw : urls) {
            String url = raw == null ? "" : raw.trim();
            if (!url.isEmpty() && known.add(url)) {
                fresh.add(new LinkItem(url, now, true, ""));
            }
        }
        if (fresh.isEmpty()) {
            return 0;
        }
        fresh.addAll(pending);
        prefs.edit().putString(KEY_PENDING, serialize(fresh)).commit();
        return fresh.size() - pending.size();
    }

    public static synchronized boolean removePending(Context context, String url) {
        SharedPreferences prefs = prefs(context);
        List<LinkItem> pending = readItems(prefs.getString(KEY_PENDING, "[]"));
        boolean removed = false;
        for (int i = pending.size() - 1; i >= 0; i--) {
            if (pending.get(i).url.equals(url)) {
                pending.remove(i);
                removed = true;
            }
        }
        if (removed) {
            prefs.edit().putString(KEY_PENDING, serialize(pending)).commit();
        }
        return removed;
    }

    public static synchronized List<LinkItem> getPending(Context context) {
        return readItems(prefs(context).getString(KEY_PENDING, "[]"));
    }

    public static synchronized void addHistory(Context context, String url, boolean ok, String message) {
        SharedPreferences prefs = prefs(context);
        List<LinkItem> history = readItems(prefs.getString(KEY_HISTORY, "[]"));
        history.add(0, new LinkItem(url, System.currentTimeMillis(), ok, message));
        while (history.size() > MAX_HISTORY) {
            history.remove(history.size() - 1);
        }
        prefs.edit().putString(KEY_HISTORY, serialize(history)).commit();
    }

    public static synchronized List<LinkItem> getHistory(Context context) {
        return readItems(prefs(context).getString(KEY_HISTORY, "[]"));
    }

    private static List<LinkItem> readItems(String raw) {
        List<LinkItem> items = new ArrayList<>();
        if (raw == null || raw.isEmpty()) {
            return items;
        }
        try {
            JSONArray array = new JSONArray(raw);
            for (int i = 0; i < array.length(); i++) {
                JSONObject object = array.optJSONObject(i);
                if (object == null) {
                    continue;
                }
                String url = object.optString("url", "");
                if (!url.isEmpty()) {
                    items.add(new LinkItem(url, object.optLong("at", 0), object.optBoolean("ok", true), object.optString("message", "")));
                }
            }
        } catch (JSONException ignored) {
            // Corrupt cache: start clean instead of crashing the share flow.
        }
        return items;
    }

    private static String serialize(List<LinkItem> items) {
        JSONArray array = new JSONArray();
        for (LinkItem item : items) {
            JSONObject object = new JSONObject();
            try {
                object.put("url", item.url);
                object.put("at", item.timestamp);
                object.put("ok", item.ok);
                object.put("message", item.message);
            } catch (JSONException ignored) {
                continue;
            }
            array.put(object);
        }
        return array.toString();
    }
}
