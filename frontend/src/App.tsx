import { Navigate, Route, Routes } from "react-router-dom";

import { HomeRedirect, RequireAdmin, RequireAuth } from "./auth/guards";
import { Layout } from "./components/Layout";
import { AllTasksPage } from "./pages/AllTasksPage";
import { HomePage } from "./pages/HomePage";
import { IssuePage } from "./pages/IssuePage";
import { LoginPage } from "./pages/LoginPage";
import { MyWorkPage } from "./pages/MyWorkPage";
import { NotificationsPage } from "./pages/NotificationsPage";
import { PeoplePage } from "./pages/PeoplePage";
import { PlanPage } from "./pages/PlanPage";
import { ProjectPage } from "./pages/ProjectPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { SetPasswordPage } from "./pages/SetPasswordPage";

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/set-password" element={<SetPasswordPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        {/* Admins land on Home, employees on My work. */}
        <Route index element={<HomeRedirect />} />
        <Route
          path="home"
          element={
            <RequireAdmin>
              <HomePage />
            </RequireAdmin>
          }
        />
        <Route
          path="tasks"
          element={
            <RequireAdmin>
              <AllTasksPage />
            </RequireAdmin>
          }
        />
        <Route path="my-work" element={<MyWorkPage />} />
        <Route path="notifications" element={<NotificationsPage />} />
        <Route path="issues/:issueId" element={<IssuePage />} />
        <Route path="projects" element={<ProjectsPage />} />
        <Route path="projects/:projectId" element={<ProjectPage />} />
        <Route
          path="projects/:projectId/plan"
          element={
            <RequireAdmin>
              <PlanPage />
            </RequireAdmin>
          }
        />
        <Route
          path="people"
          element={
            <RequireAdmin>
              <PeoplePage />
            </RequireAdmin>
          }
        />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
