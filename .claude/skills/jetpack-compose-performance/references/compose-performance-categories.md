# Compose performance categories

The seven categories below follow the audit structure of Google's official
`jetpack-compose-performance` skill
([android/skills](https://github.com/android/skills/blob/main/jetpack-compose/jetpack-compose-performance/SKILL.md)).
The wording, grouping and toolkit notes are the toolkit's own. Each category
lists its rules and the scope guards that stop a rule from being applied
where it does not help. Read the whole section of a category before
reporting a finding in it.

Version notes: `computedStateOf` needs Compose 1.13 or newer, and
`SideEffect(keys)` needs Compose 1.12 or newer. Check the project's Compose
version before proposing either.

## 1. State, snapshots and stability

Rules:

- **Defer fast reads.** A state value that changes every frame (scroll
  offset, animated progress) is read inside a lambda modifier, such as
  `Modifier.offset { }` or `Modifier.graphicsLayer { }`, so the read happens
  in the layout or draw phase instead of composition.
- **No backwards writes.** A state must not be written after it was read in
  the same pass, or written in a later phase (layout, draw) after being read
  in composition. That causes a popping first frame, jank or a recomposition
  loop.
- **No redundant state wrapping.** Do not put a synchronous value into
  `remember { mutableStateOf(...) }` only to overwrite it at the top of the
  composable before reading it. Use a local `val`, or read the value in the
  phase that needs it (for example inside `Modifier.drawWithCache`).
- **Complete `remember` keys.** Every input whose change should invalidate
  the remembered object is one of its keys. A value used only to initialize
  it, such as `initialName` in `remember { mutableStateOf(initialName) }`,
  may stay unkeyed so that later edits are kept. Each key costs a slot and
  an equality check on every recomposition, so remember only heavy
  allocations or values whose identity must survive.
- **`derivedStateOf` keys.** When wrapping `derivedStateOf`, do not pass a
  snapshot value such as `state.value` as a key; passing the `State` object
  is fine when that reference can change.
- **`computedStateOf` versus `derivedStateOf`.** On Compose 1.13 or newer,
  prefer `computedStateOf` for simple conditions over fast inputs (for
  example `scrollState.value > 0`). Keep `derivedStateOf` for heavy
  calculations read several times between invalidations. Below 1.13, use
  `remember { derivedStateOf { } }`.
- **Synchronous derivation.** Replace `produceState` plus `snapshotFlow`
  that only observe Compose state with a synchronous derived state.
- **Trivial values.** A simple boolean or a property lookup is a plain Kotlin
  getter, not a derived state.
- **Snapshot collections.** Call `toList()` on a `SnapshotStateList` before
  iterating it several times, to avoid per-element read tracking.
- **Repeated reads.** Read a `State` property once into a local at the top of
  a block.
- **No state reads in setters.** Custom setters that trigger side effects use
  a plain backing field and batch related updates.

Scope guards for stability:

- Skipping is not free. Every parameter of a skippable composable is stored
  and compared. With strong skipping, composables with unstable parameters,
  including a plain `List`, are already skipped when the instance is the
  same (`===`).
- Never add `@Stable`, `@Immutable` or `ImmutableList` to models that hold a
  `List`, `Set` or `Map`, and never propose replacing `List<T>` with
  `ImmutableList<T>` or adding it to a stability configuration file. They
  switch the comparison to `equals()`, which is `O(N)` for a collection.
- Propose removing an existing `@Stable` or `@Immutable` only when the model
  feeds a lazy layout (`LazyColumn`, `LazyRow`, a lazy grid, `Pager`,
  `ScalingLazyColumn`) **and** holds a large dataset or deeply nested
  collections. Leave every other existing annotation alone and do not report
  it.
- A flat `data class` of `val` primitives and strings in a Compose module is
  already inferred stable; do not annotate it. Add `@Stable` or `@Immutable`
  only when the compiler cannot infer stability (a class from a non-Compose
  module, an interface) **and** the data source allocates new equal
  instances on every emission **and** the class is small, flat and free of
  collections.
- Prefer making a composable cheap over forcing it to skip. Recomposition
  counts alone are not a finding; a benchmark is.

## 2. Layouts and measurement

Rules:

- **Coordinates.** Avoid `onGloballyPositioned`. Use
  `Modifier.onVisibilityChanged` for viewport tracking,
  `Modifier.onPlaced` or `Modifier.onLayoutRectChanged` for local bounds,
  and `requireLayoutCoordinates()` on demand inside a `Modifier.Node`
  handler.
- **Anchored content.** A tooltip or floating label attached to a component
  is placed by a custom `Layout` that measures both children. Storing
  coordinates in state and applying them with `offset` lags one frame and
  costs a second composition.
- **Lambda offsets.** Dynamic offsets use `Modifier.offset { IntOffset(...) }`.
- **Flat trees.** Remove wrapper `Box`es and decorative `Canvas` nodes;
  attach the modifier directly or draw with `Modifier.drawBehind`.
- **Subcomposition.** Keep `BoxWithConstraints` and `SubcomposeLayout` out of
  hot paths and lazy items; prefer standard modifiers, `Modifier.layout` or a
  `LayoutModifierNode`.
- **Intrinsics.** Use intrinsic measurement sparingly and never in deep
  nested chains.

## 3. Lazy layouts

Scope guard: `key` and `contentType` rules apply only to lazy containers
(`LazyColumn`, `LazyRow`, lazy grids). A `Column`, `Row` or `Box` looping over
a collection is not a finding under this category.

Rules:

- **Keys.** Every lazy item has a `key` that is stable, unique within the
  list and saveable in a `Bundle` (an `Int`, `Long` or `String` id from the
  data). The index is not a stable identity: it changes when items are
  inserted, removed or moved.
- **Content types.** The default `contentType` of `items` is `null`, and
  items of one content type, including `null`, already reuse each other's
  slots while scrolling. When item structures differ (headers, rows, ads),
  give each structure its own content type, for example
  `contentType = { item -> item.type }` with `items` and
  `contentType = { _, item -> item.type }` with `itemsIndexed`.
- **No index lookups.** Replace `list.indexOf(item)` inside an item with
  `itemsIndexed`.
- **Selection.** Track selection in an immutable `Set` held in
  `mutableStateOf`, in `mutableStateSetOf()` or in a map, for `O(1)`
  lookups, and pass a provider such as `isSelected: () -> Boolean` to the
  leaf composable.
- **Composition locals.** Resolve `LocalContext.current`,
  `LocalDensity.current` and similar locals once in the parent and pass the
  values down, not in every item.
- **Shared transitions.** Attach `Modifier.sharedBounds` or
  `Modifier.sharedElement` to an item only when it is visible.
- **Counts.** Read a collection's `size` directly; do not wrap it in
  `derivedStateOf`.
- **Small bounded lists.** One to about ten items render in a plain `Row` or
  `Column`; lazy virtualization costs more than it saves.
- **Hoisted flows.** Collect a shared `Flow` once above the lazy layout,
  never with `collectAsStateWithLifecycle()` per item.
- **No item effects for analytics.** Items are composed before they are on
  screen, so impression events use `Modifier.onVisibilityChanged` with a
  dwell threshold instead of `LaunchedEffect(Unit)`.

## 4. Animation and shared transitions

Rules:

- **Draw-phase reads.** Animated alpha, scale, rotation and color are read
  inside `Modifier.graphicsLayer { }`.
- **Layout-phase reads.** Animated offsets go through
  `Modifier.offset { IntOffset(...) }`; animated sizes through
  `Modifier.layout { }` or `Modifier.animateBounds`.
- **Shared elements in fast lists.** Attach shared transition modifiers only
  when the item is visible (`Modifier.onVisibilityChanged`), so prefetched
  items that are discarded do not pay for them.
- **Providers, not values.** Pass `() -> Float` to children instead of the
  animated value.
- **Animatable in nodes.** A `Modifier.Node` keeps its `Animatable` as a
  member and launches it from `onAttach()` with `coroutineScope.launch`.

## 5. Effects, lifecycle and threading

Rules:

- **No side effects in the body.** Work that changes something outside
  composition runs in `SideEffect`, `LaunchedEffect` or an event callback.
- **Synchronous work in `SideEffect`.** Do not use `LaunchedEffect` for
  non-suspending work, and do not use a `DisposableEffect` with an empty
  `onDispose {}`. On Compose 1.12 or newer `SideEffect(keys) { }` accepts
  keys; on older versions track key changes with a remembered holder inside
  `SideEffect { }`.
- **Remember heavy allocations.** Formatters, paths and expensive
  computations in the body are wrapped in `remember`.
- **Fewer effects.** Merge several `LaunchedEffect(Unit)` calls into one with
  nested `launch { }` blocks.
- **Ordering and teardown.** `DisposableEffect` runs before `SideEffect`;
  `LaunchedEffect` dispatches a coroutine asynchronously and does not wait
  for draw. Cancelling a `LaunchedEffect` has a cost, so do not cycle its
  keys during an animation or scroll.
- **Main thread.** Blocking I/O, parsing and database work move to
  `withContext(Dispatchers.IO)`, for example inside `produceState`.
- **No impression effects in lazy items.** Use `Modifier.onVisibilityChanged`
  with a dwell threshold, as in category 3.
- **Lifecycle-aware collection.** `collectAsStateWithLifecycle()` for flows
  that do background work; `collectAsState()` for light in-memory state flows
  or non-Android code.
- **Hoisted listeners.** Register listeners and `BroadcastReceiver`s once per
  screen in a `DisposableEffect`, not per lazy item.
- **Guard optional effects.** Check `if (callback != null)` before launching
  an effect for an optional callback.
- **No stale captures.** Long-running or looping effects read callbacks and
  parameters through `rememberUpdatedState`.
- **No legacy timers.** Replace `Handler.postDelayed` and `TimerTask` with
  `LaunchedEffect` and `delay()`.

## 6. Graphics and custom drawing

Rules:

- **Cache drawing objects.** Replace a decorative `Canvas` with
  `Modifier.drawWithCache`, which keeps `Path`, `Paint` and `Brush` objects
  between frames.
- **Image loading.** Load remote images with Coil's `AsyncImage` and
  drawables with `painterResource`, not a bare `Image` with hand-made
  loading.
- **Shader uniforms.** Remember the `RuntimeShader` and `ShaderBrush` in
  composition, set size uniforms in `drawWithCache` and per-frame uniforms in
  `onDrawBehind`.
- **Path reuse.** In hot draw loops use `Path.rewind()` instead of `reset()`
  to keep the allocated buffers.
- **Primitive collections.** Avoid `Pair`, `Triple` and boxed sets such as
  `HashSet<Long>` in draw code; use `androidx.collection.MutableLongSet` and
  `androidx.compose.ui.util.packInts`.

## 7. Custom modifiers with `Modifier.Node`

Rules:

- **Migrate `Modifier.composed`.** Replace it with a modifier factory, a
  `ModifierNodeElement` and a `Modifier.Node` (or a `DelegatingNode` that
  delegates to sub-nodes such as `SuspendingPointerInputModifierNode`). Pick
  the capability interfaces the modifier needs: `DrawModifierNode`,
  `LayoutModifierNode`, `SemanticsModifierNode`, or
  `CompositionLocalConsumerModifierNode` with `currentValueOf(...)`. This
  removes per-use composition overhead and lets nodes be reused.
- **Coordinates on demand.** Call `requireLayoutCoordinates()` inside a
  pointer or draw handler instead of implementing
  `GlobalPositionAwareModifierNode.onGloballyPositioned`.

Shape of a migrated modifier, with `<Feature>` standing for the modifier's
purpose:

```kotlin
fun Modifier.<feature>(color: Color) = this then <Feature>Element(color)

private data class <Feature>Element(val color: Color) :
    ModifierNodeElement<<Feature>Node>() {
    override fun create() = <Feature>Node(color)
    override fun update(node: <Feature>Node) {
        node.color = color
    }
}

private class <Feature>Node(var color: Color) : DrawModifierNode, Modifier.Node() {
    override fun ContentDrawScope.draw() {
        drawContent()
        // draw with color
    }
}
```

Official guide:
[Create custom modifiers](https://developer.android.com/develop/ui/compose/custom-modifiers).

## Sources

- [jetpack-compose-performance skill](https://github.com/android/skills/blob/main/jetpack-compose/jetpack-compose-performance/SKILL.md), android/skills on GitHub
- [What's new in Android CLI and skills](https://developer.android.com/blog/posts/android-cli-skills-compose-previews-crashlytics-profiling), Android Developers Blog, 15 December 2026
