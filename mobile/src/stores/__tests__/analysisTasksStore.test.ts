import {
  useAnalysisTasksStore,
  pruneTasks,
  selectTask,
  FINISHED_TASK_TTL_MS,
  STALE_RUNNING_TASK_MS,
  MAX_TASKS,
  type AnalysisTask,
} from "../analysisTasksStore";

function reset() {
  useAnalysisTasksStore.setState({ tasks: [], viewingId: null });
}

describe("analysisTasksStore", () => {
  beforeEach(reset);

  it("ajoute une tâche en cours en tête de liste", () => {
    const { startTask } = useAnalysisTasksStore.getState();
    startTask({ taskId: "a", url: "https://youtu.be/a" });
    startTask({ taskId: "b", url: "https://youtu.be/b", platform: "youtube" });

    const { tasks } = useAnalysisTasksStore.getState();
    expect(tasks.map((t) => t.taskId)).toEqual(["b", "a"]);
    expect(tasks[0]).toMatchObject({
      status: "running",
      progress: 0,
      seen: false,
      platform: "youtube",
    });
  });

  it("ne fait qu'avancer la progression d'une tâche en cours", () => {
    const store = useAnalysisTasksStore.getState();
    store.startTask({ taskId: "a", url: "u" });
    store.updateProgress("a", 40);
    store.updateProgress("a", 20);
    expect(selectTask(useAnalysisTasksStore.getState(), "a")?.progress).toBe(
      40,
    );
  });

  it("termine une tâche avec son résumé", () => {
    const store = useAnalysisTasksStore.getState();
    store.startTask({ taskId: "a", url: "u" });
    store.completeTask("a", { summaryId: "42", title: "Vidéo" });

    expect(selectTask(useAnalysisTasksStore.getState(), "a")).toMatchObject({
      status: "completed",
      progress: 100,
      summaryId: "42",
      title: "Vidéo",
      seen: false,
    });
  });

  it("marque vue une tâche terminée par son task_id ou son summary_id", () => {
    const store = useAnalysisTasksStore.getState();
    store.startTask({ taskId: "a", url: "u" });
    store.markSeen("a");
    // en cours : pas « vue »
    expect(selectTask(useAnalysisTasksStore.getState(), "a")?.seen).toBe(false);

    store.completeTask("a", { summaryId: "42" });
    useAnalysisTasksStore.getState().markSeen("42");
    expect(selectTask(useAnalysisTasksStore.getState(), "a")?.seen).toBe(true);
  });

  it("garde le message d'un échec", () => {
    const store = useAnalysisTasksStore.getState();
    store.startTask({ taskId: "a", url: "u" });
    store.failTask("a", "Vidéo privée");
    expect(selectTask(useAnalysisTasksStore.getState(), "a")).toMatchObject({
      status: "failed",
      error: "Vidéo privée",
    });
  });
});

describe("pruneTasks", () => {
  const now = 10 * FINISHED_TASK_TTL_MS;
  const base: AnalysisTask = {
    taskId: "x",
    url: "u",
    status: "running",
    progress: 0,
    startedAt: now,
    seen: false,
  };

  it("retire les tâches terminées depuis plus de 24 h", () => {
    const tasks: AnalysisTask[] = [
      { ...base, taskId: "fresh", status: "completed", finishedAt: now - 1000 },
      {
        ...base,
        taskId: "old",
        status: "completed",
        finishedAt: now - FINISHED_TASK_TTL_MS - 1,
      },
    ];
    expect(pruneTasks(tasks, now).map((t) => t.taskId)).toEqual(["fresh"]);
  });

  it("abandonne une tâche « en cours » depuis trop longtemps", () => {
    const tasks: AnalysisTask[] = [
      { ...base, taskId: "stale", startedAt: now - STALE_RUNNING_TASK_MS - 1 },
      { ...base, taskId: "live", startedAt: now - 1000 },
    ];
    expect(pruneTasks(tasks, now).map((t) => t.taskId)).toEqual(["live"]);
  });

  it("limite le nombre de tâches", () => {
    const tasks = Array.from({ length: MAX_TASKS + 3 }, (_, i) => ({
      ...base,
      taskId: String(i),
    }));
    expect(pruneTasks(tasks, now)).toHaveLength(MAX_TASKS);
  });
});
