import { Routes, Route, Navigate } from 'react-router-dom';
import { useAuth } from './context/AuthContext';
import ProtectedRoute from './components/ProtectedRoute';
import Login from './views/auth/login/Login';
import Register from './views/auth/register/Register';
import StudentLayout from './layouts/StudentLayout';
import TeacherLayout from './layouts/TeacherLayout';
import NotFound from './views/NotFound';

// ── Student views ──
import StudentDashboard  from './views/student/dashboard/StudentDashboard';
import CourseRoadmap     from './views/student/roadmap/CourseRoadmap';
import StudentCourses    from './views/student/courses/Courses/StudentCourses';
import Profile           from './views/student/profile/Profile';
import MyProjects        from './views/student/projects/MyProjects';
import Leaderboard       from './views/student/rankings/LeaderBoard';
import Degrees           from './views/student/degrees/DegreeCard';
import Achievements      from './views/student/achievements/Achievements';
import Dictionary        from './views/student/dictionary/Dictionary';
import StudentTeamGame   from './views/student/teamgame/StudentTeamGame';
import StudentTeamProject from './views/student/teamprojects/StudentTeamProject';
import StudentCourseStats from './views/student/stats/StudentCourseStats';
import Notifications from './views/student/notifications/Notifications';
import DailyRules from './views/student/dailyrules/DailyRules';
import Store              from './views/student/store/Store';
import EarlyLearning      from './views/student/early-learning/EarlyLearning';
import Quiz               from './views/student/quiz/Quiz';
import Duel               from './views/student/duel/Duel';
import CodeCheck          from './views/student/codecheck/CodeCheck';
import CodeTasks          from './views/student/codetasks/CodeTasks';
import CodeTaskPage       from './views/student/codetasks/CodeTaskPage';
import DailyChallenge     from './views/student/early-learning/DailyChallenge';
import StickerAlbum       from './views/student/early-learning/StickerAlbum';
import Summative          from './views/student/summative/Summative';
import TeacherSummative   from './views/teacher/summative/TeacherSummative'; // Turon summatives: status + reopen

// ── Teacher views ──
import TeacherCourses           from './views/teacher/courses/TeacherCourses/TeacherCourses';
import TeacherProfile           from './views/teacher/profile/TeacherProfile';
import TeacherReview            from './views/teacher/teacherreview/TeacherReview';
import MyStudents               from './views/teacher/mystudents/MyStudents';
import MyGroups                 from './views/teacher/mygroups/MyGroups';
import StudentProfilePage       from './views/teacher/mystudents/StudentProfile';
import TeacherStatistics        from './views/teacher/statistics/TeacherStatistics';
import TeacherFeedback          from './views/teacher/feedback/TeacherFeedback';
import TeacherCertificates      from './views/teacher/TeacherCertificates/Teachercertificates';
import TeacherStudentsRankings  from './views/teacher/StudentRankings/StudentRankings';
import TeacherTeamGame          from './views/teacher/teamgame/TeacherTeamGame';
import TeacherTeamProjects      from './views/teacher/teamprojects/TeacherTeamProjects';
import TeacherTeamProjectDetail from './views/teacher/teamprojects/TeacherTeamProjectDetail';
import TeacherTeamGameSession   from './views/teacher/teamgame/TeacherTeamGameSession';
import TeacherAchievements      from './views/teacher/TeacherAchievements/TeacherAchievements';
import ProjectLeaderboard       from './views/shared/ProjectLeaderboard/ProjectLeaderboard';
import ProjectRating            from './views/student/projectrating/ProjectRating';
import PublicProfile            from './views/public/PublicProfile/PublicProfile';
import FullStackVerify          from './views/public/FullStackVerify/FullStackVerify';
import ActivityAnalytics        from './views/teacher/activityanalytics/ActivityAnalytics';
import ErrorLogPage             from './views/teacher/errorlog/ErrorLogPage';
import TeacherCodeChecks        from './views/teacher/codechecks/TeacherCodeChecks';
import TeacherNotifications    from './views/teacher/notifications/TeacherNotifications';
import TeacherPenalties        from './views/teacher/penalties/TeacherPenalties';
import TeacherTelegram         from './views/teacher/telegram/TeacherTelegram';
import PcControl               from './views/teacher/pccontrol/PcControl';

/* ─── helpers ─── */
function RootRedirect() {
    const { user, isAuthenticated } = useAuth();
    if (!isAuthenticated) return <Navigate to="/login" replace />;
    return user?.role === 'teacher'
        ? <Navigate to="/teacher" replace />
        : <Navigate to="/student" replace />;
}

function LoginPage() {
    const { login, isAuthenticated, user } = useAuth();
    if (isAuthenticated) {
        return user?.role === 'teacher'
            ? <Navigate to="/teacher" replace />
            : <Navigate to="/student" replace />;
    }
    return <div className="app"><Login onLogin={login} /></div>;
}

function RegisterPage() {
    const { login, isAuthenticated, user } = useAuth();
    if (isAuthenticated) {
        return user?.role === 'teacher'
            ? <Navigate to="/teacher" replace />
            : <Navigate to="/student" replace />;
    }
    return <div className="app"><Register onLogin={login} /></div>;
}

function StudentProfilePageWrapper() {
    const { user, logout } = useAuth();
    return <Profile user={user} onLogout={logout} />;
}

function TeacherProfilePage() {
    const { user } = useAuth();
    return <TeacherProfile user={user} />;
}

function AppRouter() {
    return (
        <Routes>
            {/* Auth */}
            <Route path="/login"    element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />

            {/* Public profile (no auth) — sharable URL: /u/<username> */}
            <Route path="/u/:username" element={<PublicProfile />} />
            <Route path="/verify/:code" element={<FullStackVerify />} />

            {/* Kids' early-learning games, playable without an account —
                stars are tracked client-side in localStorage instead of the
                backend (see EarlyLearning.js's guest mode + the /public
                endpoints in early_learning.py). Linked from the login page. */}
            <Route path="/play" element={<EarlyLearning guest />} />
            <Route path="/play/duel" element={<Duel guest />} />
            <Route path="/play/daily" element={<DailyChallenge />} />
            <Route path="/play/:moduleId" element={<EarlyLearning guest />} />

            {/* ══════════ STUDENT ══════════ */}
            <Route
                path="/student"
                element={
                    <ProtectedRoute requiredRole="student">
                        <StudentLayout />
                    </ProtectedRoute>
                }
            >
                <Route index                                              element={<Navigate to="dashboard" replace />} />
                <Route path="dashboard"                                   element={<StudentDashboard />} />
                <Route path="profile"                                     element={<StudentProfilePageWrapper />} />
                <Route path="projects"                                    element={<MyProjects />} />
                <Route path="rankings"                                    element={<Leaderboard />} />
                <Route path="project-rating"                              element={<ProjectRating />} />
                <Route path="degrees"                                     element={<Degrees />} />
                <Route path="achievements"                               element={<Achievements />} />
                <Route path="dictionary"                                  element={<Dictionary />} />
                <Route path="team-game"                                   element={<StudentTeamGame />} />
                <Route path="team-projects"                               element={<StudentTeamProject />} />
                <Route path="duel"                                        element={<Duel />} />
                <Route path="summative"                                   element={<Summative />} />
                <Route path="daily"                                       element={<DailyChallenge />} />
                <Route path="stickers"                                    element={<StickerAlbum />} />
                <Route path="quiz"                                        element={<Quiz />} />
                <Route path="quiz/:quizId"                                element={<Quiz />} />
                <Route path="early-learning"                              element={<EarlyLearning />} />
                <Route path="early-learning/:moduleId"                    element={<EarlyLearning />} />
                <Route path="statistics"                                  element={<StudentCourseStats />} />
                <Route path="code-check/:id"                              element={<CodeCheck />} />
                <Route path="code-tasks"                                  element={<CodeTasks />} />
                <Route path="code-tasks/:id"                              element={<CodeTaskPage />} />
                <Route path="notifications"                                element={<Notifications />} />
                <Route path="daily-rules"                                  element={<DailyRules />} />

                {/* Курсы */}
                <Route path="roadmap"                                      element={<CourseRoadmap />} />
                <Route path="courses"                                     element={<StudentCourses />} />
                <Route path="courses/:courseId"                           element={<StudentCourses />} />
                <Route path="courses/:courseId/lessons/:lessonId"         element={<StudentCourses />} />
            </Route>

            {/* ══════════ TEACHER ══════════ */}
            <Route
                path="/teacher"
                element={
                    <ProtectedRoute requiredRole="teacher">
                        <TeacherLayout />
                    </ProtectedRoute>
                }
            >
                <Route index                                              element={<Navigate to="profile" replace />} />
                <Route path="profile"                                     element={<TeacherProfilePage />} />
                <Route path="review"                                      element={<TeacherReview />} />
                <Route path="penalties"                                   element={<TeacherPenalties />} />
                <Route path="telegram"                                    element={<TeacherTelegram />} />
                <Route path="summative"                                   element={<TeacherSummative />} />
                <Route path="pc"                                          element={<PcControl />} />
                <Route path="students"                                    element={<MyStudents />} />
                <Route path="students/:studentId"                         element={<StudentProfilePage />} />
                <Route path="groups"                                      element={<MyGroups />} />
                <Route path="certificates"                                element={<TeacherCertificates />} />
                <Route path="achievements"                                element={<TeacherAchievements />} />
                <Route path="statistics"                                  element={<TeacherStatistics />} />
                <Route path="feedback"                                    element={<TeacherFeedback />} />
                <Route path="daily-rules"                                 element={<DailyRules chrome={false} />} />
                <Route path="rankings"                                    element={<TeacherStudentsRankings />} /> {/* ← NEW */}
                <Route path="project-rating"                              element={<ProjectLeaderboard role="teacher" />} />
                <Route path="team-game"                                   element={<TeacherTeamGame />} />
                <Route path="team-game/:sessionId"                        element={<TeacherTeamGameSession />} />
                <Route path="team-projects"                               element={<TeacherTeamProjects />} />
                <Route path="team-projects/:id"                           element={<TeacherTeamProjectDetail />} />
                <Route path="activity-analytics"                          element={<ActivityAnalytics />} />
                <Route path="error-log"                                   element={<ErrorLogPage />} />
                <Route path="code-checks"                                 element={<TeacherCodeChecks />} />
                <Route path="notifications"                               element={<TeacherNotifications />} />
                <Route path="store"                                       element={<Store />} />
                <Route path="early-learning"                              element={<EarlyLearning />} />
                <Route path="early-learning/:moduleId"                    element={<EarlyLearning />} />

                {/* Курсы */}
                <Route path="courses"                                     element={<TeacherCourses />} />
                <Route path="courses/:courseId"                           element={<TeacherCourses />} />
                <Route path="courses/:courseId/lessons/new"               element={<TeacherCourses />} />
                <Route path="courses/:courseId/lessons/:lessonId/edit"    element={<TeacherCourses />} />
                <Route path="courses/:courseId/lessons/:lessonId"         element={<TeacherCourses />} />
            </Route>

            <Route path="/" element={<RootRedirect />} />
            <Route path="*" element={<NotFound />} />
        </Routes>
    );
}

export default AppRouter;