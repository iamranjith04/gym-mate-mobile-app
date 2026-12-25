# Gym Mate mobile design proposal

Open [preview.html](preview.html) in a browser to explore the proposed design. Select Trainee, Trainer or Owner, then select a screen or tap the phone's controls. The preview uses illustrative data and does not connect to the API. The React Native apps remain unchanged pending approval.

## Direction

The proposed visual system uses deep forest surfaces, warm off-white text and a lime accent for the primary action. Rounded cards, consistent spacing and clear type establish a readable hierarchy. Use text labels alongside icons and status indicators. Support system text scaling, screen readers, sufficient contrast and generous touch targets in the implementation.

## Screen priorities

- Trainee — Today highlights the prescribed workout, weekly context and meal plan. Workout logging and progress have dedicated destinations. Gym discovery retains list, map, search and membership requests.
- Trainer — Home prioritizes assigned trainees and plan tools. Trainee detail provides access to prescribed plans, workout history and assignment. Templates and job discovery remain available.
- Owner — Dashboard prioritizes gym totals and pending requests. Members, gym settings, forms, memberships, jobs and notifications remain available through grouped navigation.
- Shared — Sign-in, registration and onboarding use focused steps. Forms should show validation near the relevant field, clear save states and a way to resume. Preserve existing role and gym access rules.

## Implementation notes

The proposed bottom navigation has up to five primary destinations. Secondary management tools can live in a grouped workspace menu. Keep the full existing feature set accessible, including independent accounts and empty states. The preview illustrates key screens and interactions, with sample counts and simplified detail views. Live metrics must come from available API data. Avoid implying workout completion from a prescribed plan alone.

## Research

- [Apple Human Interface Guidelines, Tab bars](https://developer.apple.com/design/human-interface-guidelines/tab-bars) supports stable navigation and clear selection.
- [Material Design 3, Navigation bar](https://m3.material.io/components/navigation-bar/guidelines) recommends a small set of primary destinations and clear active states.
- [Origin UX, Fitness App UX Design](https://www.originux.com/resources/blog/fitness-app-ux-design-best-practices-and-examples/) discusses daily workout focus and fast logging. These are design references, with user testing still recommended.
