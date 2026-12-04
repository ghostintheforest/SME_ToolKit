import queue
from concurrent.futures import ThreadPoolExecutor


class BrowserWorker:
    """
    Run browser-reading functions outside Tkinter's main thread.

    Completed results are placed into a queue. Tkinter retrieves
    them later from its own thread.
    """

    def __init__(self):
        self.executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="consult-eater-browser",
        )

        self.results = queue.Queue()
        self.closed = False

    def submit(
        self,
        job_id,
        function,
        *args,
        **kwargs,
    ):
        """
        Submit one browser operation.

        job_id identifies which consultation or capture session
        owns the result.
        """
        if self.closed:
            return False

        future = self.executor.submit(
            function,
            *args,
            **kwargs,
        )

        future.add_done_callback(
            lambda completed: self._store_result(
                job_id,
                completed,
            )
        )

        return True

    def _store_result(self, job_id, future):
        """Store either the result or the exception."""
        try:
            result = future.result()

            self.results.put(
                {
                    "job_id": job_id,
                    "status": "completed",
                    "result": result,
                    "error": None,
                }
            )

        except Exception as error:
            self.results.put(
                {
                    "job_id": job_id,
                    "status": "failed",
                    "result": None,
                    "error": error,
                }
            )

    def get_completed(self):
        """Return all completed jobs without blocking."""
        completed = []

        while True:
            try:
                completed.append(
                    self.results.get_nowait()
                )
            except queue.Empty:
                break

        return completed

    def shutdown(self):
        """
        Stop accepting new work.

        cancel_futures prevents queued jobs that have not started
        from running. A job already running is allowed to finish.
        """
        if self.closed:
            return

        self.closed = True

        self.executor.shutdown(
            wait=False,
            cancel_futures=True,
        )