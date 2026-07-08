import { NavLink, Route, Routes, useLocation } from 'react-router-dom';
import Upload from './pages/Upload';
import Matches from './pages/Matches';
import RunningTasks from './pages/RunningTasks';
import Results from './pages/Results';
import TaskResult from './pages/TaskResult';
import PromptTemplates from './pages/PromptTemplates';

const NAV_ITEMS = [
  { to: '/upload', label: '视频上传' },
  { to: '/matches', label: '视频库' },
  { to: '/tasks', label: '运行任务' },
  { to: '/results', label: '分析结果' },
  { to: '/prompts', label: '提示词模板' },
];

export default function App() {
  const location = useLocation();
  const taskId = (location.pathname.startsWith('/tasks/') || location.pathname.startsWith('/results/'))
    ? location.pathname.split('/')[2]
    : null;

  return (
    <div className="app">
      <header className="app-header">
        <div className="app-header-inner">
          <h1 className="app-title">足球视频分析 Demo</h1>
          <nav className="app-nav">
            {NAV_ITEMS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  `nav-link ${isActive ? 'nav-link-active' : ''}`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>
      <main className="app-main">
        <Routes>
          <Route path="/" element={<Upload />} />
          <Route path="/upload" element={<Upload />} />
          <Route path="/matches" element={<Matches />} />
          <Route path="/tasks" element={<RunningTasks />} />
          <Route path="/tasks/:taskId" element={<TaskResult />} />
          <Route path="/results" element={<Results />} />
          <Route path="/results/:taskId" element={<TaskResult />} />
          <Route path="/prompts" element={<PromptTemplates />} />
          <Route path="/history" element={<Results />} />
        </Routes>
      </main>
      <footer className="app-footer">
        <span>Football Video Analysis</span>
        {taskId && <span>当前任务: {taskId.slice(0, 8)}…</span>}
      </footer>
    </div>
  );
}
