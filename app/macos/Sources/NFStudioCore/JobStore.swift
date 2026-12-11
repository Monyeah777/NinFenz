import Foundation

public struct JobEventRecord: Codable, Sendable {
    public var at: String
    public var status: String
    public var message: String
    public init(at: String, status: String, message: String) {
        self.at = at; self.status = status; self.message = message
    }
}

public struct JobRecord: Codable, Sendable, Identifiable {
    public var id: String
    public var title: String
    public var status: String
    public var outDir: String
    public var manifest: String
    public var files: [String]
    public var events: [JobEventRecord]
    public var createdAt: String
    public init(title: String, outDir: String, files: [String]) {
        self.id = "job_" + UUID().uuidString.prefix(8)
        self.title = title; self.status = "queued"; self.outDir = outDir; self.manifest = ""
        self.files = files; self.events = []; self.createdAt = ISO8601DateFormatter().string(from: Date())
    }
}

public final class JobStore {
    private let path: String
    private let lock = NSLock()
    public init(root: String) {
        try? FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: true)
        path = (root as NSString).appendingPathComponent("jobs.json")
    }

    public func list() -> [JobRecord] {
        lock.lock(); defer { lock.unlock() }
        return loadUnlocked()
    }

    private func loadUnlocked() -> [JobRecord] {
        guard let data = FileManager.default.contents(atPath: path) else { return [] }
        return (try? JSONDecoder().decode([JobRecord].self, from: data)) ?? []
    }

    @discardableResult public func upsert(_ job: JobRecord) -> JobRecord {
        lock.lock(); defer { lock.unlock() }
        var jobs = loadUnlocked()
        if let index = jobs.firstIndex(where: { $0.id == job.id }) { jobs[index] = job } else { jobs.insert(job, at: 0) }
        if let data = try? JSONEncoder().encode(jobs) { try? data.write(to: URL(fileURLWithPath: path)) }
        return job
    }
}

public final class BoardJobService {
    private let batch: BatchJobService
    private let store: JobStore
    public init(batch: BatchJobService, store: JobStore) { self.batch = batch; self.store = store }

    public func run(_ job: JobRecord, controller: BatchController = BatchController(), maxItems: Int = 100) -> JobRecord {
        var job = job
        job.status = "running"; store.upsert(job)
        do {
            let result = try batch.run(files: job.files, outDir: job.outDir, controller: controller, maxItems: maxItems)
            job.manifest = result.manifestPath
            job.status = result.results.allSatisfy(\.ok) ? "done" : "partial"
            for event in result.events {
                job.events.append(JobEventRecord(at: event.at, status: event.status, message: (event.file as NSString).lastPathComponent + ": " + event.message))
            }
        } catch {
            job.status = "failed"
            job.events.append(JobEventRecord(at: ISO8601DateFormatter().string(from: Date()), status: "failed", message: error.localizedDescription))
        }
        store.upsert(job); return job
    }

    public func replay(_ job: JobRecord, controller: BatchController = BatchController()) -> JobRecord {
        var replay = JobRecord(title: job.title + " (replay)", outDir: job.outDir, files: job.files)
        replay.events.append(JobEventRecord(at: ISO8601DateFormatter().string(from: Date()), status: "replay", message: "from " + job.id))
        return run(replay, controller: controller)
    }

    public func retry(_ job: JobRecord, controller: BatchController = BatchController()) -> JobRecord {
        var retry = JobRecord(title: job.title + " (retry)", outDir: job.outDir, files: job.files)
        return run(retry, controller: controller)
    }
}
