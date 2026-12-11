import { AppShell } from "./components/AppShell";
import { AnalysisProvider, useAnalysis } from "./context/AnalysisContext";
import { AnalysisOverviewPage } from "./pages/AnalysisOverviewPage";
import { ClaimExtractionPage } from "./pages/ClaimExtractionPage";
import { DashboardPage } from "./pages/DashboardPage";
import { NewAnalysisPage } from "./pages/NewAnalysisPage";
import { RepositorySnapshotPage } from "./pages/RepositorySnapshotPage";

function ActiveScreen() {
  const { activeTab } = useAnalysis();

  switch (activeTab) {
    case "dashboard":
      return <DashboardPage />;
    case "new-analysis":
      return <NewAnalysisPage />;
    case "claims":
      return <ClaimExtractionPage />;
    case "repository":
      return <RepositorySnapshotPage />;
    case "overview":
      return <AnalysisOverviewPage />;
  }
}

export function App() {
  return (
    <AnalysisProvider>
      <AppShell>
        <ActiveScreen />
      </AppShell>
    </AnalysisProvider>
  );
}

export default App;
