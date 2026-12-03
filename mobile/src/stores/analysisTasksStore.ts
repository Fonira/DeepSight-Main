/**
 * analysisTasksStore — analyses lancées par l'utilisateur et suivies en
 * arrière-plan.
 *
 * L'analyse tourne côté serveur : l'app peut quitter l'écran de progression,
 * passer en arrière-plan ou être fermée. Ce store garde la liste des tâches
 * (sauvegardée dans AsyncStorage) ; `AnalysisTaskRunner` (monté une fois à la
 * racine) interroge le statut de chaque tâche en cours tant que l'app est au
 * premier plan. À la fin, le serveur envoie aussi une notification push.
 */

import { create } from "zustand";
import type { AnalysisExtras } from "../types/v2";
import { persist, createJSONStorage } from "zustand/middleware";
import AsyncStorage from "@react-native-async-storage/async-storage";

export type AnalysisTaskStatus = "running" | "completed" | "failed";

export interface AnalysisTask {
  /** task_id renvoyé par POST /api/videos/analyze/hybrid. */
  taskId: string;
  /** URL canonique analysée (sert à relancer après un échec). */
  url: string;
  platform?: string;
  title?: string;
  thumbnail?: string;
  status: AnalysisTaskStatus;
  /** Progression réelle annoncée par le serveur (0-100). */
  progress: number;
  summaryId?: string;
  error?: string;
  startedAt: number;
  finishedAt?: number;
  /** L'utilisateur a ouvert le résultat (la carte « Prête » disparaît). */
  seen: boolean;
  /** Options supplémentaires à exécuter une fois l'analyse terminée. */
  extras?: AnalysisExtras;
}

export interface StartTaskInput {
  taskId: string;
  url: string;
  platform?: string;
  title?: string;
  thumbnail?: string;
  extras?: AnalysisExtras;
}

interface AnalysisTasksState {
  /** Plus récente en premier. */
  tasks: AnalysisTask[];
  /** Tâche ou analyse affichée à l'écran (pas de toast pour celle-là). */
  viewingId: string | null;

  startTask: (input: StartTaskInput) => void;
  updateProgress: (taskId: string, progress: number) => void;
  completeTask: (
    taskId: string,
    data: { summaryId?: string; title?: string; thumbnail?: string },
  ) => void;
  failTask: (taskId: string, error?: string) => void;
  removeTask: (taskId: string) => void;
  markSeen: (taskIdOrSummaryId: string) => void;
  setViewing: (id: string | null) => void;
  prune: (now?: number) => void;
}

/** Tâches terminées gardées 24 h (cartes « Prête » / « Échec » de l'accueil). */
export const FINISHED_TASK_TTL_MS = 24 * 60 * 60 * 1000;
/** Une tâche « en cours » depuis plus de 6 h est considérée perdue. */
export const STALE_RUNNING_TASK_MS = 6 * 60 * 60 * 1000;
export const MAX_TASKS = 10;

function patchTask(
  tasks: AnalysisTask[],
  taskId: string,
  patch: (task: AnalysisTask) => AnalysisTask,
): AnalysisTask[] {
  let changed = false;
  const next = tasks.map((task) => {
    if (task.taskId !== taskId) return task;
    changed = true;
    return patch(task);
  });
  return changed ? next : tasks;
}

/** Retire les tâches trop anciennes et limite la liste à MAX_TASKS. */
export function pruneTasks(
  tasks: AnalysisTask[],
  now: number = Date.now(),
): AnalysisTask[] {
  return tasks
    .filter((task) => {
      if (task.status === "running") {
        return now - task.startedAt < STALE_RUNNING_TASK_MS;
      }
      return now - (task.finishedAt ?? task.startedAt) < FINISHED_TASK_TTL_MS;
    })
    .slice(0, MAX_TASKS);
}

export const useAnalysisTasksStore = create<AnalysisTasksState>()(
  persist(
    (set) => ({
      tasks: [],
      viewingId: null,

      startTask: (input) =>
        set((state) => {
          const others = state.tasks.filter((t) => t.taskId !== input.taskId);
          const task: AnalysisTask = {
            ...input,
            status: "running",
            progress: 0,
            startedAt: Date.now(),
            seen: false,
          };
          return { tasks: pruneTasks([task, ...others]) };
        }),

      updateProgress: (taskId, progress) =>
        set((state) => ({
          tasks: patchTask(state.tasks, taskId, (task) =>
            task.status === "running" && progress > task.progress
              ? { ...task, progress: Math.min(progress, 100) }
              : task,
          ),
        })),

      completeTask: (taskId, data) =>
        set((state) => ({
          tasks: patchTask(state.tasks, taskId, (task) => ({
            ...task,
            status: "completed",
            progress: 100,
            summaryId: data.summaryId ?? task.summaryId,
            title: data.title ?? task.title,
            thumbnail: data.thumbnail ?? task.thumbnail,
            error: undefined,
            finishedAt: Date.now(),
          })),
        })),

      failTask: (taskId, error) =>
        set((state) => ({
          tasks: patchTask(state.tasks, taskId, (task) => ({
            ...task,
            status: "failed",
            error,
            finishedAt: Date.now(),
          })),
        })),

      removeTask: (taskId) =>
        set((state) => ({
          tasks: state.tasks.filter((t) => t.taskId !== taskId),
        })),

      markSeen: (id) =>
        set((state) => {
          let changed = false;
          const tasks = state.tasks.map((task) => {
            if (
              !task.seen &&
              task.status !== "running" &&
              (task.taskId === id || task.summaryId === id)
            ) {
              changed = true;
              return { ...task, seen: true };
            }
            return task;
          });
          return changed ? { tasks } : {};
        }),

      setViewing: (id) => set({ viewingId: id }),

      prune: (now) =>
        set((state) => {
          const tasks = pruneTasks(state.tasks, now);
          return tasks.length === state.tasks.length ? {} : { tasks };
        }),
    }),
    {
      name: "deepsight-analysis-tasks",
      storage: createJSONStorage(() => AsyncStorage),
      version: 1,
      partialize: (state) => ({ tasks: state.tasks }),
      migrate: (persisted) => persisted as AnalysisTasksState,
    },
  ),
);

/** Tâche correspondant à un id de route (task_id). */
export function selectTask(
  state: AnalysisTasksState,
  taskId: string | undefined,
): AnalysisTask | undefined {
  if (!taskId) return undefined;
  return state.tasks.find((t) => t.taskId === taskId);
}
