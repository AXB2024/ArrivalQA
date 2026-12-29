import { lazy, Suspense } from "react";
import type { ComponentProps } from "react";

import { Loading } from "./ui";

// MapLibre is by far the largest dependency, so it is only downloaded for pages with a map.
const MapView = lazy(() => import("./MapView"));

export function LazyMap(props: ComponentProps<typeof MapView>) {
  return (
    <Suspense fallback={<div className={props.className ?? "h-96"}><Loading what="Loading map" /></div>}>
      <MapView {...props} />
    </Suspense>
  );
}
