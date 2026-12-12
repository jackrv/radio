import Foundation

@main struct Main {
    static func main() {
        let initial = PTTCalibration()
        let first = initial.adding(40)
        let second = first.adding(30)
        let third = second.adding(35)
        precondition([initial, first, second, third].map(\.delay) == [1000, 220, 140, 95])
        precondition(PTTCalibration(stored: third.stored).count == 3)
        precondition(third.adding(80).stored == third.stored)
        precondition(first.adding(500).stored == first.stored)

        let click = PTTClickDetector()
        for ms in stride(from: -25, through: 0, by: 5) { click.observe(level: 0.001, ending: Double(ms)) }
        for ms in stride(from: 5, through: 25, by: 5) { click.observe(level: 0.03, ending: Double(ms)) }
        for ms in stride(from: 30, through: 65, by: 5) { click.observe(level: 0.001, ending: Double(ms)) }
        precondition(click.estimate == nil)
        click.observe(level: 0.001, ending: 70)
        precondition(click.estimate == 25)

        let late = PTTClickDetector()
        for ms in stride(from: 5, through: 125, by: 5) { late.observe(level: 0.001, ending: Double(ms)) }
        late.observe(level: 0.03, ending: 130)
        precondition(late.finished && late.estimate == nil)

        let sustained = PTTClickDetector()
        for ms in stride(from: 5, through: 355, by: 5) { sustained.observe(level: 0.03, ending: Double(ms)) }
        precondition(sustained.finished && sustained.estimate == nil)

        var waveform = ScrollingWaveform(columns: 36)
        let interval = ScrollingWaveform.sampleInterval
        waveform.advance(to: 0, level: 0)
        waveform.advance(to: interval, level: 1)
        let atEntry = waveform.bars(at: interval).max { $0.level < $1.level }!
        let halfway = waveform.bars(at: interval + interval / 2).max { $0.level < $1.level }!
        let edge = waveform.bars(at: interval * 2 - 1).max { $0.level < $1.level }!
        waveform.advance(to: interval * 2, level: 0)
        let next = waveform.bars(at: interval * 2).max { $0.level < $1.level }!
        precondition(atEntry.level > 0)
        precondition(abs(atEntry.column - 0.5 - halfway.column) < 0.0001)
        precondition(abs(edge.column - next.column) < 0.0001 && atEntry.level == next.level)
    }
}
