package com.reelbrainsave.share;

import android.app.job.JobParameters;
import android.app.job.JobService;

/** Background retries while the server is off; runs at most every ~15 minutes when a network exists. */
public class SyncJobService extends JobService {
    @Override
    public boolean onStartJob(JobParameters params) {
        new Thread(() -> {
            try {
                SyncEngine.syncNow(getApplicationContext());
            } finally {
                if (QueueStore.getPending(getApplicationContext()).isEmpty()) {
                    SyncEngine.cancel(getApplicationContext());
                } else {
                    SyncEngine.schedule(getApplicationContext());
                }
                jobFinished(params, false);
            }
        }, "reelbrainsave-job").start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return !QueueStore.getPending(this).isEmpty();
    }
}
