// mobile/src/components/study/__tests__/studyMocks.ts
//
// Doublures partagées par les tests des exercices (flashcards, quiz) :
// Reanimated et Gesture Handler n'ont pas de module natif sous Jest. Les
// gestes sont enregistrés par leur testID (`withTestId`) pour que les tests
// déclenchent leurs callbacks à la main.

/* eslint-disable @typescript-eslint/no-require-imports */

export interface MockGesture {
  enabledFlag: boolean;
  callbacks: Record<string, (event: Record<string, number>) => void>;
}

export const mockGestures: Record<string, MockGesture> = {};

export function reanimatedMock() {
  const React = require("react");
  const { View } = require("react-native");
  const AnimatedView = React.forwardRef(
    (props: Record<string, unknown>, ref: unknown) => {
      const { entering: _e, exiting: _x, layout: _l, ...rest } = props;
      return React.createElement(View, { ...rest, ref });
    },
  );
  const layoutAnimation = () => {
    const chain: Record<string, () => unknown> = {};
    for (const name of ["duration", "delay", "springify", "damping"]) {
      chain[name] = () => chain;
    }
    return chain;
  };
  return {
    __esModule: true,
    default: { View: AnimatedView },
    // Stable d'un rendu à l'autre, comme la vraie valeur partagée (les
    // effets qui en dépendent ne doivent pas se relancer à chaque rendu).
    useSharedValue: (value: unknown) => React.useRef({ value }).current,
    useAnimatedStyle: () => ({}),
    withTiming: (
      to: unknown,
      _config?: unknown,
      done?: (ok: boolean) => void,
    ) => {
      done?.(true);
      return to;
    },
    withSpring: (to: unknown) => to,
    withSequence: (...steps: unknown[]) => steps[steps.length - 1],
    interpolate: () => 0,
    runOnJS: (fn: (...args: unknown[]) => unknown) => fn,
    Extrapolation: { CLAMP: "clamp" },
    Easing: { bezier: () => (t: number) => t },
    FadeIn: layoutAnimation(),
    FadeInDown: layoutAnimation(),
  };
}

export function gestureHandlerMock() {
  const { View } = require("react-native");
  const makeGesture = () => {
    const gesture: MockGesture & Record<string, unknown> = {
      enabledFlag: true,
      callbacks: {},
    };
    const self = () => gesture;
    gesture.enabled = (on: boolean) => {
      gesture.enabledFlag = on;
      return gesture;
    };
    gesture.activeOffsetX = self;
    gesture.failOffsetY = self;
    for (const name of ["onBegin", "onStart", "onUpdate", "onEnd"]) {
      gesture[name] = (fn: (event: Record<string, number>) => void) => {
        gesture.callbacks[name] = fn;
        return gesture;
      };
    }
    gesture.withTestId = (id: string) => {
      mockGestures[id] = gesture;
      return gesture;
    };
    return gesture;
  };
  return {
    Gesture: {
      Pan: makeGesture,
      Tap: makeGesture,
      Race: (...gestures: unknown[]) => gestures[0],
    },
    GestureDetector: ({ children }: { children: unknown }) => children,
    GestureHandlerRootView: View,
  };
}
