import { useCallback, useEffect, useState } from "react";
import { api } from "./api/client";
import { Layout, type NavSection } from "./components/Layout";
import { NewProjectModal } from "./components/NewProjectModal";
import { AssetLibrary } from "./pages/AssetLibrary";
import { ComingSoonModule } from "./pages/ComingSoonModule";
import { AutoPipeline } from "./pages/AutoPipeline";
import { DashboardOverview } from "./pages/DashboardOverview";
import { ExportHistory } from "./pages/ExportHistory";
import { FinalReview } from "./pages/FinalReview";
import { MusicVideoStudio } from "./pages/MusicVideoStudio";
import { ProjectWorkspace } from "./pages/ProjectWorkspace";
import { ScriptEditor } from "./pages/ScriptEditor";
import { StoryboardStudio } from "./pages/StoryboardStudio";
import { TopicResearch } from "./pages/TopicResearch";
import { VideoAssembly } from "./pages/VideoAssembly";
import { VoiceoverAudioPage } from "./pages/VoiceoverAudioPage";
import type { Asset, DashboardStats, Project, Scene } from "./types/studio";

export function App() {
  const [activeNav, setActiveNav] = useState<NavSection>("overview");
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<number | null>(null);
  const [scenes, setScenes] = useState<Scene[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [modalOpen, setModalOpen] = useState(false);

  const loadBaseData = useCallback(async () => {
    const [statsData, projectsData] = await Promise.all([
      api.getStats(),
      api.listProjects(),
    ]);
    setStats(statsData);
    setProjects(projectsData);
    if (projectsData.length > 0 && selectedProjectId === null) {
      setSelectedProjectId(projectsData[0].id);
    }
  }, [selectedProjectId]);

  const loadProjectDetails = useCallback(async (projectId: number) => {
    const [scenesData, assetsData] = await Promise.all([
      api.listScenes(projectId),
      api.listAssets(projectId),
    ]);
    setScenes(scenesData);
    setAssets(assetsData);
  }, []);

  useEffect(() => {
    loadBaseData();
  }, [loadBaseData]);

  useEffect(() => {
    if (selectedProjectId !== null) {
      loadProjectDetails(selectedProjectId);
    }
  }, [selectedProjectId, loadProjectDetails]);

  const activeProject =
    projects.find((p) => p.id === selectedProjectId) ?? null;

  const refreshAll = useCallback(async () => {
    await loadBaseData();
    if (selectedProjectId !== null) {
      await loadProjectDetails(selectedProjectId);
    }
  }, [loadBaseData, loadProjectDetails, selectedProjectId]);

  return (
    <>
      <Layout
        activeNav={activeNav}
        onSelectNav={setActiveNav}
        projects={projects}
        selectedProjectId={selectedProjectId}
        onSelectProject={(id) => setSelectedProjectId(id)}
        onNewProject={() => setModalOpen(true)}
      >
        {activeNav === "overview" && (
          <DashboardOverview
            stats={stats}
            projects={projects}
            selectedProjectId={selectedProjectId}
            onSelectProject={(id) => setSelectedProjectId(id)}
            onRefresh={refreshAll}
            onOpenProject={(id) => {
              setSelectedProjectId(id);
              setActiveNav("project");
            }}
            onOpenSceneFolder={(id) => {
              setSelectedProjectId(id);
              setActiveNav("storyboard");
            }}
            onNewProject={() => setModalOpen(true)}
            onOpenMusicVideo={() => setActiveNav("music_video")}
          />
        )}

        {activeNav === "music_video" && <MusicVideoStudio />}

        {activeNav === "auto_pipeline" && (
          <AutoPipeline
            onOpenProject={(projectId) => {
              setSelectedProjectId(projectId);
              refreshAll();
              setActiveNav("storyboard");
            }}
            onRefresh={refreshAll}
          />
        )}

        {activeNav === "project" && (
          <ProjectWorkspace
            project={activeProject}
            scenes={scenes}
            assets={assets}
            onRefresh={refreshAll}
          />
        )}

        {activeNav === "images" && (
          <AssetLibrary
            project={activeProject}
            scenes={scenes}
            assets={assets}
            filterType="image"
            title="Image Library"
            onRefresh={refreshAll}
          />
        )}

        {activeNav === "clips" && (
          <AssetLibrary
            project={activeProject}
            scenes={scenes}
            assets={assets}
            filterType="video_clip"
            title="Video Clips Library"
            onRefresh={refreshAll}
          />
        )}

        {activeNav === "voiceover" && (
          <VoiceoverAudioPage
            project={activeProject}
            scenes={scenes}
            onRefresh={refreshAll}
          />
        )}

        {activeNav === "topic_research" && (
          <TopicResearch
            onProjectCreated={(created) => {
              setSelectedProjectId(created.id);
              refreshAll();
              setActiveNav("script_editor");
            }}
          />
        )}

        {activeNav === "script_editor" && (
          <ScriptEditor project={activeProject} onRefresh={refreshAll} />
        )}

        {activeNav === "storyboard" && (
          <StoryboardStudio
            project={activeProject}
            scenes={scenes}
            onRefresh={refreshAll}
          />
        )}

        {activeNav === "timeline" && (
          <VideoAssembly
            project={activeProject}
            scenes={scenes}
            assets={assets}
            onExported={refreshAll}
          />
        )}

        {activeNav === "review" && (
          <FinalReview project={activeProject} onRefresh={refreshAll} />
        )}

        {activeNav === "exports" && <ExportHistory project={activeProject} />}
      </Layout>

      <NewProjectModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        onCreated={(created) => {
          setSelectedProjectId(created.id);
          refreshAll();
          setActiveNav("project");
        }}
      />
    </>
  );
}

export default App;
